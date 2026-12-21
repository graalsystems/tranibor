# SPDX-License-Identifier: Apache-2.0
"""S89-27: the personal bundle, `deploy/personal/compose.yaml`, and its two edges (ADR 0242 §6-7, 0240-0241).

A personal installation is one person's production on their own computer. What these tests hold, by
reading the bundle's files (running them is the CI job `personal-install`, S89-32):

- only published images: the release's `tranibor-*` images at the CLI's version AND the release's digest
  (both from `release.env`), third-party images pinned by digest, nothing built;
- every platform service says `TRANIBOR_ENV=personal`;
- no platform service reaches the Docker socket, whose holder can `docker inspect` the container that
  carries the person's subscription token (ADR 0264 §6), by a mount, a parent directory of the socket,
  `volumes_from`, a shared namespace, a device, a capability or a volume driver; the `runner` profile's
  one service, the person's own runner, is the only container that mounts it, and the only one that
  mounts its state;
- only the edge publishes a port, on `127.0.0.1`;
- PostgreSQL keeps `fsync`, in its command, its environment and its first-start scripts, and its data
  lives on a named volume; a backup holds the person's data and none of the volumes that hold a secret;
- no secret is written in the bundle, in the compose file, either Caddyfile or the first-start scripts:
  each one is a required variable of the generated `secrets.env`, and the first-start scripts read theirs
  inside psql, never on a command line, where any local account reads it (#2579);
- no service can be handed a subscription variable: no pass-through entry, no `env_file`;
- one Caddy per door, each on its own networks: the loopback door's (`edge`, `Caddyfile`) on `platform`
  and `runs`, the relay door's (`edge-relay`, `Caddyfile.relay`) on `platform` and `relay`, listening on
  its own address there and nowhere else, so what reaches one listener never reaches the other; the
  machines' routes and the owner's sign-in are routed on the loopback listener only.

The API's own reading of the bundle's settings is checked too: a variable the API does not read would
otherwise pass every test above and leave the installation without, say, its run doors.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import ipaddress
import os
import posixpath
import re
import shlex
import shutil
import subprocess
from base64 import b64encode
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit

import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from fastapi.routing import APIRoute
from tranibor_api import doors
from tranibor_api.config import Settings
from tranibor_api.egress.config import EgressSettings
from tranibor_api.internal_api_guard import guard_of
from tranibor_api.main import API_PREFIX
from tranibor_api.personal_installation import refuse_what_the_settings_forbid
from tranibor_api.routers import auth as auth_routes
from tranibor_api.secret_store import ENV_KEKS
from tranibor_contracts.env import FORMER_PREFIX, PREFIX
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

#: The variables a test strips from its own environment: the platform's, and any left under the former name.
PREFIXES = (PREFIX, FORMER_PREFIX)

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "deploy" / "personal"
COMPOSE = BUNDLE / "compose.yaml"
GUIDE = ROOT / "docs" / "personal.md"

#: The service names the bundle's pieces answer to: the edge is also the run door's name on the `runs`
#: network (ADR 0262 §12), so it is spelled in the API's settings and in the Caddyfile alike.
EDGE, API, WEB, WORKER, EGRESS, POSTGRES = "edge", "api", "web", "worker", "egress", "postgres"
#: The relay door's own Caddy: on `relay`, the relay agent reaches it by the name `edge` too (ADR 0244 §3,
#: `edge:8443` in `packages/contracts/relay.yaml`).
EDGE_RELAY = "edge-relay"
#: The networks each door's edge is on, and no other: the loopback door is the computer's (its port on
#: 127.0.0.1) and the runs' (`runs`); the relay door is the relay agent's alone (`relay`). `platform` is
#: where both reach the API and the console, and neither listens there for anyone but the platform.
DOOR_NETWORKS = {doors.LOOPBACK: {"platform", "runs"}, doors.RELAY: {"platform", "relay"}}
#: Where a Caddy container reads its configuration.
CADDYFILE_TARGET = "/etc/caddy/Caddyfile"
#: The console's pages that only the loopback door serves: where an owner ticket is exchanged (ADR 0242 §4,
#: ADR 0244 §11), next to the API's own list, `doors.LOOPBACK_ONLY`.
CONSOLE_LOOPBACK_ONLY = ("/auth/owner",)
#: The profile whose one service is the person's own runner, the only container with the socket.
RUNNER_PROFILE = "runner"
#: The release's images the bundle runs (`tranibor_core.publishing.IMAGE_COMPONENTS`).
PLATFORM_COMPONENTS = ("api", "orchestrator", "web")
RUNNER_COMPONENTS = ("outpost", "runner")
#: The relay agent's image: the relay's own, which holds the agent (`tranibor-relay agent`, ADR 0244 §1).
RELAY_COMPONENTS = ("relay",)
#: The relay's own host and the relay door's name, as `tranibor local relay enable` gives them (S89-43).
RELAY_URL = "https://relay.example.org"
RELAY_HOST = "a2b3c4d5e6f7.relay.example.org"
#: The relay agent's service, on the `relay` network beside the relay door's edge.
RELAY_AGENT = "relay-agent"
#: How the bundle names the release's version: the CLI's own (ADR 0243 §2), never a default.
VERSION_VARIABLE = "TRANIBOR_VERSION"
#: The named volumes a backup holds (S89-30): the person's data. A backup holds no secret (ADR 0242 §7).
BACKED_UP = frozenset({"pgdata", "objectstore"})
#: The named volumes that hold secrets and are never backed up: the runner's state (the subscription
#: token at rest, the runner's identity key) and the relay edge's (the relay certificate's key and Caddy's
#: internal CA key, which never leave the edge, ADR 0244 §5) and the relay agent's (its key, S89-43).
NEVER_BACKED_UP = frozenset({"runner-state", "edge-data", "edge-config", "relay-agent-state"})
#: What a container engine's control socket looks like, whatever the engine and the path.
SOCKETS = re.compile(r"docker\.sock|podman\.sock|/run/docker|/run/podman|TRANIBOR_DOCKER_SOCKET", re.I)
#: Where an engine's socket lives on a host: a bind of one of these, or of a directory above one, hands
#: the engine over.
SOCKET_PATHS = (
    "/var/run/docker.sock",
    "/run/docker.sock",
    "/var/run/podman/podman.sock",
    "/run/podman/podman.sock",
)
#: What shares the host, another container or a device with a service. Each is a way to the socket or to
#: what the runner holds: `volumes_from` hands over the runner's mounts, a `pid` shared with the runner
#: reaches `/proc/<pid>/root`, a device or `SYS_ADMIN` mounts the host's disk, a secret or a config is a
#: bind of a host file, `extends` brings a service these guards never read.
SHARING = (
    "privileged",
    "pid",
    "ipc",
    "uts",
    "userns_mode",
    "cgroup",
    "network_mode",
    "volumes_from",
    "devices",
    "device_cgroup_rules",
    "cap_add",
    "secrets",
    "configs",
    "extends",
)
#: The one bind source of the data directory a platform service may have: a file named there.
DATA_DIR_FILE = re.compile(r"\$\{TRANIBOR_DATA_DIR:\?[^}]*\}/(?!\.\.?$)[A-Za-z0-9._-]+")
#: PostgreSQL settings that trade durability for speed (the development install's, `compose.yaml`), in a
#: configuration line, a `-c` option or SQL (`= off`, `TO off`).
UNDURABLE_SETTINGS = re.compile(
    r"\b(fsync|full_page_writes)\s*(=|\s+to\s+)\s*'?(off|false|0|no)\b"
    r"|\bsynchronous_commit\s*(=|\s+to\s+)\s*'?off\b",
    re.I,
)
#: The server's options that do the same.
UNDURABLE_FLAGS = re.compile(r"--no-sync|(^|\s)-N(\s|$)|(^|\s)-F(\s|$)")
#: SQL that sets a durability setting for the server, a database or a role, whatever the value: the
#: bundle's first-start scripts have no reason to.
DURABILITY_SET = re.compile(
    r"\balter\s+(system|database|role|user)\b[^;]*?\bset\s+(fsync|synchronous_commit|full_page_writes)\b",
    re.I | re.S,
)
#: An environment variable whose value is a secret (a path to a key is not: `_FILE`).
SECRET_NAME = re.compile(r"SECRET|PASSWORD|PWD|KEKS|TOKEN|KEY", re.I)
#: The variables a subscription travels in, beyond the core's list: whatever names an OAuth token or the
#: vendor CLI's own configuration (ADR 0264 §4-5).
SUBSCRIPTION_NAMES = re.compile(r"OAUTH|^CLAUDE_|^ANTHROPIC_AUTH_TOKEN$|^GEMINI_|^GOOGLE_", re.I)
#: A vendor CLI's credentials on disk (ADR 0264 §6, `SECRET_FILE_PATTERNS`).
SUBSCRIPTION_FILES = re.compile(r"\.claude|\.credentials\.json|oauth_creds\.json|\.gemini|gcloud", re.I)

#: Variables of the API's environment that no settings class declares, each read where it says.
READ_ELSEWHERE = {
    ENV_KEKS: "tranibor_api.secret_store (the sealed secrets' keyring, ADR 0058)",
    ENV_CODEC_KEYS: "tranibor_core.temporal_connection (the payload codec, ADR 0220)",
    AGENT_ISOLATION_ENV: "tranibor_core.agent_isolation (an agent's own container, ADR 0146)",
}
#: Variables `secrets.env` holds for a story that has not landed: each leaves this list when its setting
#: exists (the test below fails until it does).
PLANNED: dict[str, str] = {}


# ───────────────────────────── reading the compose file ─────────────────────────────


def _bundle() -> dict[str, Any]:
    loaded = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict), f"{COMPOSE.relative_to(ROOT)} is not a mapping"
    return loaded


def _services() -> dict[str, dict[str, Any]]:
    return dict(_bundle()["services"])


def _runner_names(document: Mapping[str, Any]) -> set[str]:
    """The services of the `runner` profile: the person's own runner."""
    services = document["services"]
    return {n for n, s in services.items() if RUNNER_PROFILE in (s.get("profiles") or [])}


def _runner_services() -> dict[str, dict[str, Any]]:
    runners = _runner_names(_bundle())
    return {n: s for n, s in _services().items() if n in runners}


def _platform_services() -> dict[str, dict[str, Any]]:
    """Every service but the person's own runner: what the platform runs, and must not overreach."""
    runner = _runner_services()
    return {n: s for n, s in _services().items() if n not in runner}


def _networks(service: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """A service's networks, both spellings, each with its settings (`{}` for none)."""
    raw = service.get("networks") or {}
    if isinstance(raw, list):
        return {str(name): {} for name in raw}
    return {str(name): dict(settings or {}) for name, settings in raw.items()}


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
    #: `bind`, `volume` or `tmpfs`, as compose reads the entry: a short one is a bind when its source,
    #: resolved, is a path (`.`, `/` or `~` first), a named volume otherwise.
    kind: str


def _mounts(service: Mapping[str, Any]) -> list[Mount]:
    found: list[Mount] = []
    for entry in service.get("volumes") or []:
        if isinstance(entry, dict):
            source, target = str(entry.get("source", "")), str(entry["target"])
            kind = str(entry.get("type") or "volume")
            found.append(Mount(source, target, bool(entry.get("read_only")), kind))
            continue
        # The source may hold interpolations with colons: cut at the colons outside them.
        text = str(entry)
        cuts = [i for i, c in enumerate(_blank_interpolations(text)) if c == ":"]
        pieces = [text[a + 1 : b] for a, b in zip([-1, *cuts], [*cuts, len(text)], strict=True)]
        path = _resolve(pieces[0], _sample_paths(), unknown="/unknown").startswith((".", "/", "~"))
        read_only = len(pieces) > 2 and "ro" in pieces[2].split(",")
        found.append(Mount(pieces[0], pieces[1], read_only, "bind" if path else "volume"))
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


def _resolve(text: str, values: Mapping[str, str], *, unknown: str | None = None) -> str:
    """What compose makes of a string given `values`: a required variable must be among them, or takes
    `unknown` when one is given."""
    out, index = [], 0
    for name, op, rest, start, end in _interpolations(text):
        out.append(text[index:start])
        if op in (":?", "?"):
            if name not in values and unknown is not None:
                out.append(unknown)
                index = end
                continue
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


def _release_env() -> list[str]:
    """The variables `release.env` holds, as the bundle declares them for `tranibor local up` (S89-28)."""
    return list(_bundle()["x-release-env"])


def _sample_release() -> dict[str, str]:
    """What `tranibor local up` writes from a signed release: its version and each image's digest."""
    return {
        name: "0.0.0-test"
        if name == VERSION_VARIABLE
        else f"sha256:{hashlib.sha256(name.encode()).hexdigest()}"
        for name in _release_env()
    }


def _sample_secrets() -> dict[str, str]:
    """Values of the right shapes for every variable of `secrets.env`: what `tranibor local init` writes."""
    return dict(_generated_secrets())


@functools.cache
def _generated_secrets() -> dict[str, str]:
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
    """What the bundle is given: the CLI's settings, `release.env` and `secrets.env`. A home directory names
    no one (`/home/user`, ADR 0157)."""
    return {
        VERSION_VARIABLE: "0.0.0-test",
        "TRANIBOR_DATA_DIR": "/home/user/.local/share/tranibor",
        "TRANIBOR_OWNER_EMAIL": "owner@example.org",
        "TRANIBOR_RELAY_URL": RELAY_URL,
        "TRANIBOR_RELAY_HOST": RELAY_HOST,
        **_sample_secrets(),
        **_sample_release(),
        **overrides,
    }


@functools.cache
def _sample_paths() -> Mapping[str, str]:
    """Paths a mount source resolves to, for the variables a test does not otherwise give: the data
    directory of `_settings_values`."""
    return MappingProxyType({"TRANIBOR_DATA_DIR": _settings_values()["TRANIBOR_DATA_DIR"]})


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


#: Caddy's environment placeholders, substituted when the Caddyfile is read: `{$NAME}`, `{$NAME:default}`.
CADDY_ENV = re.compile(r"\{\$([A-Za-z_][A-Za-z0-9_]*)(?::([^}]*))?\}")


def _caddyfile(path: Path, environment: Mapping[str, str]) -> list[Block]:
    """A Caddyfile as Caddy reads it in a container with `environment`."""
    text = CADDY_ENV.sub(lambda m: environment.get(m.group(1)) or m.group(2) or "", path.read_text("utf-8"))
    root = Block(head=[])
    stack = [root]
    for number, raw in enumerate(text.splitlines(), start=1):
        tokens = shlex.split(raw, comments=True)
        if not tokens:
            continue
        if tokens == ["}"]:
            stack.pop()
            assert stack, f"{path.name}:{number}: a closing brace too many"
            continue
        opens = tokens[-1] == "{"
        block = Block(head=tokens[:-1] if opens else tokens)
        stack[-1].body.append(block)
        if opens:
            stack.append(block)
    assert len(stack) == 1, f"{path.name} leaves a block open"
    return root.body


def _tokens(blocks: list[Block]) -> Iterator[str]:
    """Every token of a Caddyfile, comments left out."""
    for block in blocks:
        yield from block.head
        yield from _tokens(block.body)


@dataclass(frozen=True)
class Edge:
    """A Caddy service of the bundle, and its Caddyfile as it reads it."""

    service: str
    path: Path
    blocks: list[Block]


def _edges() -> dict[str, Edge]:
    """Every service that reads a Caddyfile, by name."""
    found: dict[str, Edge] = {}
    for name, service in _services().items():
        configs = [m for m in _mounts(service) if m.target == CADDYFILE_TARGET]
        if not configs:
            continue
        (config,) = configs
        assert config.read_only and config.source.startswith("./"), f"{name}: its Caddyfile is the bundle's"
        path = BUNDLE / config.source
        found[name] = Edge(name, path, _caddyfile(path, _resolved_env(name, _settings_values())))
    return found


@dataclass(frozen=True)
class Listener:
    address: str
    scheme: str
    port: int
    site: Block
    #: The service that serves it, and its Caddyfile.
    edge: Edge

    @property
    def binds(self) -> list[list[str]]:
        return [line.head[1:] for line in self.site.body if line.head[:1] == ["bind"]]


def _listeners() -> dict[str, Listener]:
    """The edges' sites, by the door each one names: `loopback` and `relay`, each served once."""
    found: dict[str, Listener] = {}
    for edge in _edges().values():
        for block in edge.blocks:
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
            assert doors_named[0] not in found, f"the {doors_named[0]} door is served twice"
            found[doors_named[0]] = Listener(address, scheme, port, block, edge)
    return found


def _global_options(edge: Edge) -> Block:
    (options,) = [block for block in edge.blocks if not block.head]
    return options


def _server_options(listener: Listener) -> Block:
    """The `servers` options Caddy applies to a listener: the first block with no address or with the
    listener's own, `<bind>:<port>` (`httpcaddyfile.applyServerOptions` compares the strings: a block for
    `:8443` does not apply to a site bound to an address)."""
    bound = listener.binds[0][0] if listener.binds else ""
    listen = f"{bound}:{listener.port}"
    for block in _global_options(listener.edge).body:
        if block.head[:1] == ["servers"] and block.head[1:] in ([], [listen]):
            return block
    raise AssertionError(f"{listener.edge.path.name}: no `servers` options apply to {listen}")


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


def _one_required(text: str) -> str | None:
    """The variable `text` is, when it is exactly one required interpolation (`${NAME:?message}`)."""
    found = list(_interpolations(text))
    if len(found) != 1:
        return None
    name, op, _, start, end = found[0]
    return name if (op, start, end) == (":?", 0, len(text)) else None


def test_only_published_images_and_nothing_is_built() -> None:
    """The release's images by the CLI's version AND the release's digest: a tag moves, and the bytes a person
    pulls are the signed release's whatever the registry's tag says (S80-04's rule, which
    `tests/architecture/test_supply_chain_pinned.py` holds for every compose file)."""
    release = _release_env()
    assert VERSION_VARIABLE in release, "release.env carries the release's version"
    allowed = {
        PUBLISHING.image_name(c): c for c in (*PLATFORM_COMPONENTS, *RUNNER_COMPONENTS, *RELAY_COMPONENTS)
    }
    for name, service in _services().items():
        assert "build" not in service, f"{name} is built: the personal bundle runs published images only"
        image = str(service["image"])
        repository, _, reference = image.partition(":")
        if repository in allowed:
            tag, at, digest = reference.partition("@${")
            digest_variable = _one_required("${" + digest) if at else None
            expected = f"TRANIBOR_{allowed[repository].upper()}_DIGEST"
            assert _one_required(tag) == VERSION_VARIABLE and digest_variable == expected, (
                f"{name}: a release image at the CLI's version and the release's digest "
                f"(`:${{{VERSION_VARIABLE}:?…}}@${{{expected}:?…}}`), got {image}"
            )
            assert expected in release, f"{name}: release.env does not declare {expected}"
            continue
        assert PUBLISHING.registry not in image, f"{name}: {image} is not an image the release publishes"
        assert re.search(r":[^/@]+@sha256:[0-9a-f]{64}$", image), f"{name}: {image} is not pinned by digest"
    used = {v for s in _services().values() for v in _variables(str(s["image"]))}
    assert set(release) <= used, f"release.env variables no image reads: {sorted(set(release) - used)}"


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


def overreach(document: Mapping[str, Any]) -> list[str]:
    """Every way a platform service of `document` reaches the engine's socket, the host or the runner's
    state: a mount of the socket or of a directory above it, any bind but a file of the bundle or of the data
    directory, the runner's volume, a volume whose driver mounts a host path, a namespace, a device or a
    capability shared, an engine variable, an included file."""
    problems: list[str] = []
    if "include" in document:
        problems.append("the bundle includes other files: their services meet none of these guards")
    volumes = dict(document.get("volumes") or {})
    for name, volume in volumes.items():
        for key in ("driver", "driver_opts", "external"):
            if key in (volume or {}):
                problems.append(f"volume {name} sets `{key}`: a volume's driver can mount a host path")
    services = document["services"]
    runners = _runner_names(document)
    runner_state = {m.source for n in runners for m in _mounts(services[n]) if m.kind == "volume"}
    for name, service in services.items():
        if name in runners:
            continue
        problems += [f"{name} sets `{key}`: {service[key]}" for key in SHARING if service.get(key)]
        for option in service.get("security_opt") or []:
            if re.search(r"unconfined|label[:=]disable", str(option)):
                problems.append(f"{name} runs unconfined: {option}")
        env = _env(service)
        problems += [
            f"{name} is pointed at an engine: {k}" for k in ("DOCKER_HOST", "CONTAINER_HOST") if k in env
        ]
        for mount in _mounts(service):
            problems += _mount_overreach(name, mount, volumes, runner_state)
    return problems


def _mount_overreach(
    service: str, mount: Mount, volumes: Mapping[str, Any], runner_state: set[str]
) -> list[str]:
    if SOCKETS.search(mount.source):
        return [f"{service} mounts a container engine's socket: {mount.source}"]
    if mount.kind == "tmpfs":
        return []
    if mount.kind == "volume":
        if mount.source not in volumes:
            return [f"{service} mounts {mount.source!r}, which is no named volume of the bundle"]
        if mount.source in runner_state:
            return [f"{service} mounts {mount.source}, the runner's state (its subscription token at rest)"]
        return []
    if mount.kind != "bind":
        return [f"{service} mounts a {mount.kind}: {mount.source}"]
    resolved = posixpath.normpath(_resolve(mount.source, _sample_paths(), unknown="/unknown"))
    if any(s == resolved or s.startswith(resolved.rstrip("/") + "/") for s in SOCKET_PATHS):
        return [f"{service} binds {mount.source}, which holds an engine's socket"]
    if mount.source.startswith("./"):
        inside = (BUNDLE / mount.source).resolve()
        if inside == BUNDLE.resolve() or BUNDLE.resolve() in inside.parents:
            return []
        return [f"{service} binds {mount.source}, outside the bundle"]
    if DATA_DIR_FILE.fullmatch(mount.source):
        return []
    return [f"{service} binds the host's {mount.source}: only a file of the bundle or of the data directory"]


def test_no_platform_service_mounts_the_docker_socket() -> None:
    """ADR 0264 §6: whoever holds the socket can `docker inspect` the container that carries the person's
    subscription token. No platform container reaches it, directly or not (`overreach`)."""
    assert {API, WORKER, WEB, EDGE, EDGE_RELAY, POSTGRES, EGRESS} <= set(_platform_services())
    assert overreach(_bundle()) == []


def _secret_file(document: dict[str, Any]) -> None:
    document["secrets"] = {"engine": {"file": "/var/run/docker.sock"}}
    document["services"][WORKER]["secrets"] = ["engine"]


def _bind_volume(document: dict[str, Any]) -> None:
    document["volumes"]["host"] = {"driver_opts": {"type": "none", "o": "bind", "device": "/var/run"}}
    document["services"][WORKER]["volumes"] = ["host:/host"]


#: A platform service handed the socket, the host or the runner's state without naming the socket: the
#: finding's three (`volumes_from`, a parent directory, the runner's volume) and their kin.
INDIRECT: dict[str, Callable[[dict[str, Any]], None]] = {
    "volumes_from the runner": lambda d: d["services"][WORKER].update(volumes_from=["runner:ro"]),
    "the socket's directory": lambda d: d["services"][WORKER].update(volumes=["/var/run:/host/var/run"]),
    "the host's root": lambda d: d["services"][WORKER].update(
        volumes=[{"type": "bind", "source": "/", "target": "/host", "read_only": True}]
    ),
    "/run, by a default": lambda d: d["services"][WORKER].update(volumes=["${ENGINE_DIR:-/run}:/engine"]),
    "the runner's state": lambda d: d["services"][WORKER].update(volumes=["runner-state:/srv/state:ro"]),
    "a home directory": lambda d: d["services"][WORKER].update(volumes=["${HOME}/.docker:/root/.docker"]),
    "out of the bundle": lambda d: d["services"][WORKER].update(volumes=["../../:/repository:ro"]),
    "the data directory": lambda d: d["services"][WORKER].update(
        volumes=["${TRANIBOR_DATA_DIR:?the data directory}:/data:ro"]
    ),
    "a device": lambda d: d["services"][WORKER].update(devices=["/dev/sda:/dev/sda"]),
    "a capability": lambda d: d["services"][WORKER].update(cap_add=["SYS_ADMIN"]),
    "the runner's processes": lambda d: d["services"][WORKER].update(pid="service:runner"),
    "the host's user namespace": lambda d: d["services"][WORKER].update(userns_mode="host"),
    "the host's IPC": lambda d: d["services"][WORKER].update(ipc="host"),
    "unconfined": lambda d: d["services"][WORKER].update(security_opt=["seccomp:unconfined"]),
    "an engine variable": lambda d: d["services"][WORKER]["environment"].update(DOCKER_HOST="tcp://x:2375"),
    "a secret's file": _secret_file,
    "a volume's driver": _bind_volume,
    "an included file": lambda d: d.update(include=["more.yaml"]),
}


@pytest.mark.parametrize("mutation", INDIRECT.values(), ids=list(INDIRECT))
def test_the_socket_guard_catches_what_reaches_the_socket_indirectly(
    mutation: Callable[[dict[str, Any]], None],
) -> None:
    """Each of these passed the guard that looked for the socket's name only (the review of S89-27)."""
    mutated = copy.deepcopy(_bundle())
    mutation(mutated)
    assert overreach(mutated), "the guard lets it through"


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
    on_runs = {n for n, s in _platform_services().items() if "runs" in _networks(s)}
    assert on_runs == {EDGE, EGRESS}, f"on the runs network: {sorted(on_runs)}"
    assert "runs" not in _networks(_services()[API]), "runs never reach the API but through the edge"
    outside = [n for n in _networks(_services()[EGRESS]) if not networks[n].get("internal")]
    assert outside, "the egress proxy is the runs network's one way out"


def test_the_relay_network_is_internal_and_holds_the_relay_edge_and_the_agent_alone() -> None:
    """ADR 0242 §6: only the relay agent reaches the relay listener. The `relay` network is internal, its
    addresses are fixed (the relay listener binds one of them), and no service but the relay door's edge and
    the agent is on it: neither the loopback door's edge nor anything a run can reach."""
    network = _bundle()["networks"]["relay"]
    assert network.get("internal") is True, "the relay agent's way out is its own network, not this one"
    (pool,) = network["ipam"]["config"]
    ipaddress.ip_network(_resolve(str(pool["subnet"]), {}))
    on_relay = {n for n, s in _platform_services().items() if "relay" in _networks(s)}
    assert on_relay == {EDGE_RELAY, RELAY_AGENT}, f"on the relay network: {sorted(on_relay)}"


LETS_ENCRYPT = "https://acme-v02.api.letsencrypt.org/directory"


def test_the_relay_agent_is_hardened_and_reaches_the_relay_door_alone() -> None:
    """ADR 0244 §3, §6: the agent dials out, listens on nothing, reaches `edge:8443` and nothing of the
    platform, writes only its own volume, and its healthcheck is the agent's own status."""
    agent = _services()[RELAY_AGENT]
    assert agent.get("read_only") is True
    assert agent.get("cap_drop") == ["ALL"]
    assert "no-new-privileges:true" in (agent.get("security_opt") or [])
    assert set(_networks(agent)) == {"relay", "outside"}, "never `platform`: it could reach the API"
    assert agent["environment"]["TRANIBOR_RELAY_AGENT_TARGET"] == "edge:8443", (
        "the one place a phone's bytes are spliced to"
    )
    assert agent["healthcheck"]["test"] == ["CMD", "tranibor-relay", "agent", "status"]
    assert agent["command"] == ["agent", "run"]
    assert not agent.get("ports") and not agent.get("expose")
    assert agent.get("profiles") == ["relay"]


def test_the_relay_edge_is_absent_without_the_relay_profile() -> None:
    assert _services()[EDGE_RELAY].get("profiles") == ["relay"]


def test_the_relay_door_takes_its_certificate_by_tls_alpn_01_from_lets_encrypt_by_default() -> None:
    """ADR 0244 §5: HTTP-01 is off (the relay carries TLS and nothing else), and the default authority is
    Let's Encrypt's production directory: the end-to-end test names another through the same variable, so
    only this test sees the default."""
    text = (BUNDLE / "Caddyfile.relay").read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    block = re.search(r"issuer acme \{(?P<body>[^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", code)
    assert block is not None, "the relay door's certificate comes from an `issuer acme` block"
    body = block.group("body")
    assert re.search(r"^\s*disable_http_challenge\s*$", body, re.M), "HTTP-01 is off"
    assert not re.search(r"disable_tlsalpn_challenge", body), "TLS-ALPN-01 is the method"
    assert re.search(rf"^\s*dir \{{\$TRANIBOR_RELAY_ACME_CA:{re.escape(LETS_ENCRYPT)}\}}\s*$", body, re.M)
    assert "tls internal" not in code
    default = _services()[EDGE_RELAY]["environment"]["TRANIBOR_RELAY_ACME_CA"]
    assert default.endswith(f":-{LETS_ENCRYPT}}}"), "the compose default is Let's Encrypt's production too"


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


def test_the_runs_way_out_is_the_proxy_a_runner_s_policy_names_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A person's runner hands each run its policy's `runs.egress_proxy` (S89-24), by default the contract's:
    the bundle's egress proxy answers at that name and port on the `runs` network, so a runner whose policy
    leaves it out hands its runs the one way out the runs network has, which asks the API what each run may
    reach (its provider's hosts for a subscription run)."""
    proxy = urlsplit(OutpostRunsPolicy().egress_proxy or "")
    assert proxy.hostname == EGRESS, (
        f"a runner's policy names `{proxy.hostname}`, the bundle's proxy `{EGRESS}`"
    )
    assert "runs" in _services()[EGRESS]["networks"], "the proxy is on the runs network"
    _environment_of(EGRESS, monkeypatch)
    assert proxy.port == EgressSettings(_env_file=None).port, "the proxy listens on the port a runner names"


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


def undurable(text: str, *, script: bool = False) -> list[str]:
    """What in `text` turns PostgreSQL's durability off: a setting (`fsync=off`, `TO off`), a server option
    (`-F`, `--no-sync`), and in a first-start script any `ALTER SYSTEM` (or a database's or a role's `SET`)
    of `fsync`, `synchronous_commit` or `full_page_writes`, whatever its value."""
    found = [m.group(0) for m in UNDURABLE_SETTINGS.finditer(text)]
    if script:
        found += [m.group(0) for m in DURABILITY_SET.finditer(text)]
    else:
        found += [m.group(0) for m in UNDURABLE_FLAGS.finditer(text)]
    return found


def _first_start_scripts() -> list[Path]:
    """The files the PostgreSQL image runs on an empty volume: the bundle's directory mounted there."""
    (scripts,) = [m for m in _mounts(_services()[POSTGRES]) if m.target == "/docker-entrypoint-initdb.d"]
    assert scripts.read_only and scripts.source.startswith("./"), "the first-start scripts are the bundle's"
    found = sorted(p for p in (BUNDLE / scripts.source).rglob("*") if p.is_file())
    assert found, "the bundle's first-start scripts are where the roles are made"
    return found


def test_postgres_keeps_fsync() -> None:
    postgres = _services()[POSTGRES]
    for key in ("command", "entrypoint"):
        value = postgres.get(key) or []
        words = " ".join(value) if isinstance(value, list) else str(value)
        assert not undurable(words), f"PostgreSQL trades durability away in its {key}: {words}"
    environment = " ".join(f"{k}={v}" for k, v in _env(postgres).items())
    assert not undurable(environment), f"PostgreSQL trades durability away: {environment}"
    for script in _first_start_scripts():
        text = script.read_text(encoding="utf-8")
        assert not undurable(text, script=True), f"{script.name} trades durability away: {undurable(text)}"
    volumes = _bundle()["volumes"]
    (data,) = [m for m in _mounts(postgres) if m.target.startswith("/var/lib/postgresql")]
    assert data.source in volumes, "the database lives on a named volume, kept across `down`"
    assert volumes[data.source].get("name"), "the database's volume has a fixed name the backups address"


@pytest.mark.parametrize(
    "line",
    [
        "ALTER SYSTEM SET fsync = off;",
        "ALTER SYSTEM SET fsync TO off;",
        "ALTER SYSTEM SET synchronous_commit TO 'off';",
        "alter system set full_page_writes = false;",
        "ALTER SYSTEM SET fsync = on;",
        "ALTER DATABASE tranibor SET synchronous_commit = off;",
        "ALTER ROLE tranibor_app SET synchronous_commit TO off;",
        'echo "fsync = off" >> "$PGDATA/postgresql.conf"',
        "PGOPTIONS='-c full_page_writes=off' psql",
    ],
)
def test_a_first_start_script_that_turns_durability_off_is_caught(line: str) -> None:
    """The finding: `ALTER SYSTEM SET fsync = off` in `initdb/01-roles.sh` passed every test."""
    (text,) = [t for t in (p.read_text(encoding="utf-8") for p in _first_start_scripts()) if "\nSQL\n" in t]
    assert not undurable(text, script=True)
    assert undurable(text.replace("\nSQL\n", f"\n{line}\nSQL\n"), script=True)


#: A variable expanded by the shell: `$NAME` or `${NAME…}`.
_EXPANDED = re.compile(r"\$\{?(TRANIBOR_[A-Z0-9_]+)")


def _command_lines(text: str) -> list[str]:
    """Each command of a shell script, its `\\` continuations joined, a here-document's body left out."""
    commands: list[str] = []
    pending = ""
    ending: str | None = None
    for line in text.splitlines():
        if ending is not None:
            ending = None if line.strip() == ending else ending
            continue
        pending += line
        if pending.endswith("\\"):
            pending = pending[:-1]
            continue
        heredoc = re.search(r"<<-?\s*['\"]?([A-Za-z_]+)['\"]?", pending)
        ending = heredoc.group(1) if heredoc else None
        commands.append(pending)
        pending = ""
    return commands


def secrets_on_a_command_line(text: str) -> list[str]:
    """The `TRANIBOR_` variables a script expands into a command's arguments (#2579): a container's process
    is a process of the host, whose argv any local account reads in `/proc/<pid>/cmdline`. A `: "${…:?}"`
    check expands into nothing a process carries, and is not one."""
    found: list[str] = []
    for command in _command_lines(text):
        if command.lstrip().startswith(":"):
            continue
        found += _EXPANDED.findall(command.split("<<", 1)[0])
    return found


def test_no_first_start_script_puts_a_password_on_a_command_line() -> None:
    for script in _first_start_scripts():
        text = script.read_text(encoding="utf-8")
        assert not secrets_on_a_command_line(text), (
            f"{script.name} puts {secrets_on_a_command_line(text)} in a process's argv: read it inside psql "
            "with `\\getenv` instead"
        )
        for name in re.findall(r"\$\{(TRANIBOR_DB_[A-Z_]+_PASSWORD):\?", text):
            assert re.search(rf"^\\getenv \w+ {name}$", text, re.MULTILINE), (
                f"{script.name} never reads {name}"
            )


def test_a_password_on_a_command_line_is_caught() -> None:
    """The finding's own script: three `-v name="$…"` arguments of psql."""
    before = (
        'psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" \\\n'
        '  -v app_password="$TRANIBOR_DB_APP_PASSWORD" \\\n'
        "  -v litellm_password=\"${TRANIBOR_DB_LITELLM_PASSWORD}\" <<'SQL'\n"
        "CREATE ROLE x PASSWORD :'app_password';\n"
        "SQL\n"
    )
    assert secrets_on_a_command_line(before) == ["TRANIBOR_DB_APP_PASSWORD", "TRANIBOR_DB_LITELLM_PASSWORD"]
    checked = ": \"${TRANIBOR_DB_APP_PASSWORD:?from secrets.env}\"\npsql <<'SQL'\n\\getenv p X\nSQL\n"
    assert secrets_on_a_command_line(checked) == []


def test_a_backup_holds_the_person_s_data_and_no_secret() -> None:
    """ADR 0242 §7: a backup holds no secret. `x-backups` says which named volume S89-30 backs up; the
    volumes the runner and the edges mount hold the subscription token, the runner's identity key, the
    relay certificate's key and Caddy's internal CA key, and are never among them."""
    declared = _bundle()["x-backups"]
    volumes = set(_bundle()["volumes"])
    assert set(declared["data"]) == BACKED_UP and set(declared["never"]) == NEVER_BACKED_UP
    assert BACKED_UP.isdisjoint(NEVER_BACKED_UP) and volumes == BACKED_UP | NEVER_BACKED_UP, (
        f"every named volume is backed up or never is: {sorted(volumes)}"
    )
    holders = {*_runner_services(), *_edges()}
    assert {EDGE, EDGE_RELAY} <= holders
    for name in holders:
        for mount in _mounts(_services()[name]):
            if mount.kind == "volume":
                assert mount.source in NEVER_BACKED_UP, f"{name}'s {mount.source} holds a secret"
    for name in (POSTGRES, "objectstore"):
        held = {m.source for m in _mounts(_services()[name]) if m.kind == "volume"}
        assert held and held <= BACKED_UP, f"{name}'s data is backed up"


def test_the_long_running_services_come_back_after_a_restart() -> None:
    for name, service in _platform_services().items():
        if service.get("restart") == "no" or service.get("profiles"):
            continue
        assert service.get("restart") == "unless-stopped", f"{name} does not come back after a reboot"


# ───────────────────────────── secrets ─────────────────────────────


#: The bundle's files, by their path in it, as the tests read them at collection.
#: A `__pycache__` is what an import of the bundle's `backup.py` leaves (ignored by git, never shipped).
BUNDLE_FILES = sorted(
    p.relative_to(BUNDLE).as_posix()
    for p in BUNDLE.rglob("*")
    if p.is_file() and "__pycache__" not in p.parts
)
#: Shapes a secret written in a file would have: a subscription token and a provider's key, spelled in
#: pieces so that no scanner of this repository takes this file for a leak.
WRITTEN_SECRETS = {
    "a Claude subscription token": "sk-ant-" + "oat01-" + "Zq7" * 30,
    "an AWS key": "AKIA" + "Q7ZQ" * 4,
}


def _bundle_files() -> dict[str, str]:
    """Every file of the bundle as it is written, comments included, by its path in it: the compose file,
    the Caddyfile of each edge, the first-start scripts. What the secret scan reads."""
    return {name: (BUNDLE / name).read_text(encoding="utf-8") for name in BUNDLE_FILES}


def literal_secrets(files: Mapping[str, str]) -> list[str]:
    """Each secret's or subscription credential's shape written in a file of the bundle."""
    return [
        f"{name}: {label}"
        for name, text in files.items()
        for label in [*scan_secrets(text), *shapes_in(text)]
    ]


def _mounted_from_the_bundle() -> set[str]:
    """Every file a service mounts from the bundle's own directory, by its path in it."""
    mounted: set[str] = set()
    for service in _services().values():
        for mount in _mounts(service):
            if mount.kind != "bind" or not mount.source.startswith("./"):
                continue
            source = BUNDLE / mount.source
            found = [source] if source.is_file() else sorted(source.rglob("*"))
            mounted |= {f.relative_to(BUNDLE).as_posix() for f in found if f.is_file()}
    return mounted


def test_the_secret_scan_reads_every_file_of_the_bundle_as_written() -> None:
    """The review of S89-27: the scan read `Caddyfile` alone, and a secret in `Caddyfile.relay`, where the
    relay's settings will go (S89-43), passed it. It reads every file of the bundle, the ones each edge and
    PostgreSQL mount among them."""
    edges = {edge.path.relative_to(BUNDLE).as_posix() for edge in _edges().values()}
    assert len(edges) == len(DOOR_NETWORKS), f"one Caddyfile per door: {sorted(edges)}"
    mounted = _mounted_from_the_bundle()
    assert edges <= mounted and any(name.startswith("initdb/") for name in mounted)
    files = _bundle_files()
    assert mounted <= set(files), (
        f"files a service mounts that the secret scan does not read: {sorted(mounted - set(files))}"
    )
    written = {name: (BUNDLE / name).read_text(encoding="utf-8") for name in BUNDLE_FILES}
    assert {name: files.get(name) for name in BUNDLE_FILES} == written, (
        "the scan reads each file as it is written, its comments included"
    )


@pytest.mark.parametrize("secret", WRITTEN_SECRETS.values(), ids=list(WRITTEN_SECRETS))
@pytest.mark.parametrize("name", BUNDLE_FILES)
def test_a_secret_written_in_any_file_of_the_bundle_is_caught(name: str, secret: str) -> None:
    """A secret in a comment is in the file all the same: whoever reads the bundle reads it."""
    files = _bundle_files()
    assert name in files, f"{name} is a file of the bundle the secret scan does not read"
    assert not literal_secrets(files)
    files[name] += f"\n# {secret}\n"
    assert literal_secrets(files), f"a secret written in {name} passes the scan"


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
    # The compose file's values as compose reads them (an escape undone), and every file as it is written.
    values = {"compose.yaml, its values": "\n".join(_strings(_bundle()))}
    assert not literal_secrets(values | _bundle_files()), "a secret's shape written in the bundle"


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
    """ADR 0264 §6: none of the bundle's services, the person's runner included, can be handed a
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
    # The runner keeps the token at rest in its state (`tranibor_outpost.secrets`, a 0600 file where a
    # container has no keychain): its volume is the runner's alone.
    ((runner_name, runner),) = _runner_services().items()
    state = {m.source for m in _mounts(runner) if m.kind == "volume"}
    assert state, "the runner keeps its state on a named volume"
    for name, service in _services().items():
        if name != runner_name:
            shared = state & {m.source for m in _mounts(service) if m.kind == "volume"}
            assert not shared, f"{name} mounts the runner's {sorted(shared)}"


def test_the_guide_says_the_gateway_s_keys_are_api_keys() -> None:
    """The optional provider keys reach the gateway, a third-party image that refuses no subscription shape
    at start (the API and the workers do, `refuse_in_environment`), and compose takes them from the shell
    before `secrets.env`. Until `tranibor local up` refuses a shape in what it hands compose (S89-28), the
    guide says each one is an API key, never a subscription token."""
    guide = GUIDE.read_text(encoding="utf-8")
    _, optional = _secrets_env()
    assert optional, "the gateway's provider keys are the optional variables of secrets.env"
    for name in optional:
        assert f"`{name}`" in guide, f"docs/personal.md does not name {name}"
    assert "never a subscription token" in guide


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
    assert settings.outposts, "TRANIBOR_OUTPOSTS is on: the personal runner is an outpost (ADR 0262)"
    assert settings.personal_runners_on
    assert settings.outposts_door_signing_key and settings.outposts_door_keys
    assert settings.outposts_door_origin == loopback, (
        "the door, as the runner signs it: the loopback listener, the runner running on the computer (#2935)"
    )
    assert set(settings.run_door_hosts) == {"127.0.0.1", "localhost", EDGE}, (
        "the run doors are the computer's loopback and the edge's name on `runs`, and nothing public"
    )
    assert settings.internal_api_guard == "enforce"
    assert urlsplit(settings.internal_api_url).hostname == EDGE, "runs call back through the edge"
    assert settings.loopback_url == loopback
    assert settings.public_url == loopback, "without the relay, the console's address is the loopback one"
    assert settings.trusted_proxy_hops == 1, "the edge is the one proxy in front of the API"
    url = urlsplit(settings.database_url)
    assert (url.username, url.hostname) == ("tranibor_app", POSTGRES), "the API is no superuser (RLS)"
    assert len(settings.bootstrap_admin_emails) == 1
    refuse_what_the_settings_forbid(settings)


def test_each_edge_is_never_reconfigured_and_serves_no_port_80() -> None:
    """The global options of both Caddyfiles: no admin API (nothing reconfigures an edge at run time) and
    no automatic HTTPS redirect listener on :80 (`off` on the loopback door, which has no TLS;
    `disable_redirects` on the relay door, whose site names its own port)."""
    expected_https = {doors.LOOPBACK: ["off"], doors.RELAY: ["disable_redirects"]}
    for door, listener in _listeners().items():
        options = _global_options(listener.edge).body
        heads = {line.head[0]: line.head[1:] for line in options if line.head}
        where = listener.edge.path.name
        assert heads.get("admin") == ["off"], f"{where}: the admin endpoint is on"
        assert heads.get("auto_https") == expected_https[door], (
            f"{where}: auto_https is {heads.get('auto_https')}"
        )
        assert heads.get("persist_config") == ["off"], f"{where}: the configuration is persisted"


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
        "the orchestrator's executor is the outpost alone (ADR 0262 §6)"
    )
    assert "TRANIBOR_EXECUTORS_ALLOWED" not in _env(_services()[WORKER]), "no second executor"
    assert urlsplit(settings.callback_url).hostname == EDGE
    assert not settings.fakes


def test_the_workers_offer_runs_at_a_run_door(monkeypatch: pytest.MonkeyPatch) -> None:
    """The workers place each offer (`DatabaseRunOffers`, over `services.outpost_runs.offer_run`), which
    refuses an address no run door names (ADR 0262 §12): the run doors the API opens are the workers' too,
    or every run of the person's runner is refused `no_run_door`."""
    from tranibor_api.services.outpost_runs import run_door_refusal

    _environment_of(WORKER, monkeypatch)
    callback = f"{OrchestratorSettings(_env_file=None).callback_url}/api/v1/internal"
    seen_by_the_workers = Settings(_env_file=None)
    assert (
        run_door_refusal(
            callback, doors=seen_by_the_workers.run_door_hosts, environment=seen_by_the_workers.env
        )
        is None
    ), f"the workers would refuse to send a runner to {callback}"
    assert set(seen_by_the_workers.run_door_hosts) == set(_api_settings(monkeypatch).run_door_hosts), (
        "one list of run doors, the API's and the workers'"
    )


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


def test_each_door_has_an_edge_of_its_own_on_its_own_networks() -> None:
    """ADR 0242 §6 and ADR 0244 §3: only the relay agent reaches the relay listener, and the loopback
    listener is the computer's and the runs'. A Caddy listens on every network it joins, so one Caddy for
    both doors on `platform`, `runs` and `relay` let a run's agent on `runs` present a PROXY header to the
    relay listener under any address it chose, and the relay agent reach the loopback listener (the review
    of S89-27, reproduced with the real image). One Caddy per door, each on its door's networks only; run
    with the real image by `test_personal_edge_networks.py`."""
    listeners = _listeners()
    assert set(listeners) == {doors.LOOPBACK, doors.RELAY}
    assert (
        listeners[doors.LOOPBACK].edge.service == EDGE and listeners[doors.RELAY].edge.service == EDGE_RELAY
    )
    for door, listener in listeners.items():
        served = [d for d, other in listeners.items() if other.edge.service == listener.edge.service]
        assert served == [door], f"{listener.edge.service} serves {served}: one door per edge"
        networks = set(_networks(_services()[listener.edge.service]))
        assert networks == DOOR_NETWORKS[door], f"{listener.edge.service} is on {sorted(networks)}"
    for name, service in _services().items():
        networks = set(_networks(service))
        assert "runs" not in networks or name != listeners[doors.RELAY].edge.service
        assert "relay" not in networks or name != listeners[doors.LOOPBACK].edge.service
    loopback, relay = listeners[doors.LOOPBACK], listeners[doors.RELAY]
    assert loopback.scheme == "http" and relay.scheme == "https", "the relay door is TLS, ended at the edge"
    published = str(_services()[EDGE]["ports"][0]).rsplit(":", 1)[1]
    assert published == str(loopback.port), "the published port is the loopback listener's"
    assert not _services()[EDGE_RELAY].get("ports"), "the relay listener is published nowhere"


def test_the_relay_listener_listens_on_the_relay_network_alone() -> None:
    """The relay edge is also on `platform`, to reach the API and the console: its listener binds its own
    fixed address on `relay`, so nothing on `platform` connects to it, and the relay agent reaches it by the
    name the relay contract gives it, `edge:8443`."""
    relay = _listeners()[doors.RELAY]
    service = _services()[relay.edge.service]
    assert len(relay.binds) == 1 and len(relay.binds[0]) == 1, f"one address to bind, got {relay.binds}"
    bound = ipaddress.ip_address(relay.binds[0][0])
    on_relay = _networks(service)["relay"]
    assert bound == ipaddress.ip_address(_resolve(str(on_relay["ipv4_address"]), {})), (
        "the relay listener binds the edge's own address on `relay`"
    )
    (pool,) = _bundle()["networks"]["relay"]["ipam"]["config"]
    assert bound in ipaddress.ip_network(_resolve(str(pool["subnet"]), {}))
    assert on_relay.get("aliases") == [EDGE] and relay.port == 8443, "the relay agent dials `edge:8443`"
    assert not _listeners()[doors.LOOPBACK].binds, "the loopback listener answers on its two networks"


def test_a_proxy_header_is_required_on_the_relay_listener_and_accepted_nowhere_else() -> None:
    """The relay agent hands the phone's address in a PROXY v2 header (ADR 0244 §3). `fallback_policy
    require` refuses a connection without one; who may send one is who reaches the listener at all (the
    `bind` above). No `allow`: Caddy gives a source it allows the `USE` policy, under which the header is
    optional (`caddyhttp/proxyprotocol.ListenerWrapper.Provision`, 2.10.2), so it would only loosen this."""
    relay = _listeners()[doors.RELAY]
    options = _server_options(relay)
    wrappers = [b for b in options.body if b.head == ["listener_wrappers"]]
    assert wrappers and [b.head[0] for b in wrappers[0].body] == ["proxy_protocol", "tls"]
    proxy = {line.head[0]: line.head[1:] for line in wrappers[0].body[0].body}
    assert proxy.get("fallback_policy") == ["require"], f"a connection without a PROXY header: {proxy}"
    assert "allow" not in proxy, "an allowed source may send no header at all"
    assert ["protocols", "h1", "h2"] in [b.head for b in options.body], "no HTTP/3: the relay is TCP"
    for edge in _edges().values():
        if edge.service != relay.edge.service:
            assert "proxy_protocol" not in list(_tokens(edge.blocks)), (
                f"{edge.path.name} takes a PROXY header"
            )


def test_the_edge_sets_the_door_from_the_listener_over_the_client_s() -> None:
    """ADR 0242 §6: each listener SETS `X-Tranibor-Door`, replacing what a client sent; nothing adds to it
    or sets it anywhere else."""
    for door, listener in _listeners().items():
        lines = [b.head for b in listener.site.body if b.head[:1] == ["request_header"]]
        assert lines == [["request_header", "X-Tranibor-Door", door]], f"{listener.address}: {lines}"
    for edge in _edges().values():
        tokens = [token.lower() for token in _tokens(edge.blocks)]
        assert sum(doors.HEADER in t for t in tokens) == 1, f"{edge.path.name}: the door header, once"
        assert tokens.count("request_header") == 1 and "header_up" not in tokens, (
            f"{edge.path.name}: nothing else sets a request header"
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
        # The relay door: a phone. The machines' routes and the owner's sign-in answer 404 at the edge.
        (doors.RELAY, "/outposts/v1/poll", "404"),
        (doors.RELAY, "/outposts", "404"),
        (doors.RELAY, "/OUTPOSTS/v1/poll", "404"),
        (doors.RELAY, "/api/v1/internal", "404"),
        (doors.RELAY, "/api/v1/internal/runs/r1/events", "404"),
        (doors.RELAY, "/Api/V1/Internal/runs/r1/events", "404"),
        (doors.RELAY, "/api/v1/auth/owner", "404"),
        (doors.RELAY, "/API/v1/Auth/Owner", "404"),
        (doors.RELAY, "/auth/owner", "404"),
        (doors.RELAY, "/api/v1/me", API),
        (doors.RELAY, "/api/v1/auth/device/session", API),
        (doors.RELAY, "/api/v1/auth/methods", API),
        (doors.RELAY, "/api/v1/webhooks/github", API),
        (doors.RELAY, "/pair", WEB),
        (doors.RELAY, "/auth/ownership", WEB),
        (doors.RELAY, "/", WEB),
    ],
)
def test_the_edge_routes_per_listener(door: str, path: str, expected: str) -> None:
    assert _route(_listeners()[door], path) == expected


def test_the_owner_s_sign_in_is_among_the_routes_only_the_loopback_door_reaches() -> None:
    """ADR 0244 §11: on the relay listener the owner's sign-in answers 404 at the edge and again at the API,
    as the machines' routes do. The API's route is in `doors.LOOPBACK_ONLY` (what its door guard refuses on
    the relay door); the console's page that posts to it is `CONSOLE_LOOPBACK_ONLY`."""
    (owner,) = [
        route
        for route in auth_routes.router.routes
        if isinstance(route, APIRoute) and route.operation_id == "signInAsOwner"
    ]
    assert f"{API_PREFIX}{owner.path}" in doors.LOOPBACK_ONLY
    for page in CONSOLE_LOOPBACK_ONLY:
        assert (ROOT / "apps" / "web" / "src" / "app" / page.strip("/") / "page.tsx").is_file(), page


def test_the_relay_listener_refuses_every_route_only_the_loopback_door_reaches() -> None:
    """The API's own list (`doors.LOOPBACK_ONLY`) and the console's (`CONSOLE_LOOPBACK_ONLY`) are what the
    edge refuses on the relay listener, below and at each prefix; the loopback listener sends each of them
    to the API or to the console."""
    listeners = _listeners()
    for prefixes, upstream in ((doors.LOOPBACK_ONLY, API), (CONSOLE_LOOPBACK_ONLY, WEB)):
        for prefix in prefixes:
            for path in (prefix, f"{prefix}/", f"{prefix}/anything/below"):
                assert _route(listeners[doors.RELAY], path) == "404", path
                assert _route(listeners[doors.LOOPBACK], path) == upstream, path
    for probe in doors.DOORLESS:
        assert _route(listeners[doors.LOOPBACK], probe) == API
        assert _route(listeners[doors.RELAY], probe) != API, f"{probe} is the supervisor's, not a phone's"


def test_the_edge_s_upstreams_are_the_bundle_s_services() -> None:
    services = _services()
    for listener in _listeners().values():
        networks = set(_networks(services[listener.edge.service]))
        for line in listener.site.body:
            for answer in line.body:
                if answer.head[:1] == ["reverse_proxy"]:
                    host, _, port = answer.head[1].partition(":")
                    assert host in services, f"{listener.address}: {host} is no service of the bundle"
                    assert port, f"{listener.address}: {answer.head[1]} names no port"
                    assert networks & set(_networks(services[host])), (
                        f"{listener.address}: {host} unreachable"
                    )
    assert EDGE in services and set(_networks(services[EDGE])) >= {"runs"}


# ───────────────────────────── compose itself ─────────────────────────────


def test_compose_reads_the_bundle(tmp_path: Path) -> None:
    """`docker compose config` reads the file with a generated `secrets.env` and a `release.env`, every
    profile on. Skipped where no Docker CLI with Compose is installed; the CI job `personal-install`
    (S89-32) starts it."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(PREFIXES)}
    docker = shutil.which("docker")
    version = [docker or "docker", "compose", "version"]
    if docker is None or subprocess.run(version, check=False, capture_output=True, env=env).returncode:
        pytest.skip("no Docker CLI with Compose here")
    files = {}
    for file, values in (("secrets.env", _sample_secrets()), ("release.env", _sample_release())):
        lines = []
        for name, value in values.items():
            assert "'" not in value
            lines.append(f"{name}='{value}'")
        files[file] = tmp_path / file
        files[file].write_text("\n".join(lines) + "\n", encoding="utf-8")
    env |= {"TRANIBOR_DATA_DIR": str(tmp_path), "TRANIBOR_OWNER_EMAIL": "o@example.org"}
    env |= {"TRANIBOR_RELAY_URL": RELAY_URL, "TRANIBOR_RELAY_HOST": RELAY_HOST}
    release = ["--env-file", str(files["release.env"])]
    base = [docker, "compose", "-f", str(COMPOSE), "--env-file", str(files["secrets.env"]), *release]
    for profiles in ([], ["--profile", RUNNER_PROFILE, "--profile", "gateway", "--profile", "relay"]):
        command = [*base, *profiles, "config", "--quiet"]
        done = subprocess.run(command, check=False, capture_output=True, text=True, env=env)
        assert done.returncode == 0, done.stderr
    # Without secrets.env, compose refuses to start and names the file; without release.env, the release.
    bare = [docker, "compose", "-f", str(COMPOSE), *release, "config", "--quiet"]
    refused = subprocess.run(bare, check=False, capture_output=True, text=True, env=env)
    assert refused.returncode != 0 and "secrets.env" in refused.stderr
    unreleased = [docker, "compose", "-f", str(COMPOSE), "--env-file", str(files["secrets.env"]), "config"]
    refused = subprocess.run([*unreleased, "--quiet"], check=False, capture_output=True, text=True, env=env)
    assert refused.returncode != 0 and "release.env" in refused.stderr


def test_the_development_install_is_not_the_personal_bundle() -> None:
    """The two compose projects never share containers or volumes, and the development one stays `dev`."""
    development = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    assert development["name"] != _bundle()["name"]
    assert development["x-platform-env"]["TRANIBOR_ENV"] == "dev"
    named = {v.get("name") for v in (_bundle().get("volumes") or {}).values() if isinstance(v, dict)}
    assert all(n and n.startswith(_bundle()["name"]) for n in named), f"volumes outside the project: {named}"
