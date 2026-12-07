# SPDX-License-Identifier: Apache-2.0
"""Scenario 1, end to end: a phone, through the relay, on the person's own subscription (S89-47).

The story the personal installation is for, walked once with its real parts and nothing mocked between them:

1. the person's computer runs the bundle (`tranibor local init`, `up`) and its runner, and logs in with a
   subscription token (a canary: a token of the vendor's shape with no account behind it, held by the runner's
   own state and by nothing else);
2. the installation is paired with a relay (the relay itself, Pebble as the certificate authority, a test DNS)
   and its relay door's edge obtains `<id>.<relay-domain>` from the CA by ACME TLS-ALPN-01 through the relay;
3. the owner, on the loopback door, makes a pairing link, and a PHONE (Chromium, 390x844, touch, a virtual
   authenticator) opens it over the relay, makes a passkey on the relay's name, files a request in the
   personal space, and approves the brief and then the deliverable of the run the person's runner made on
   that subscription (a fake ACP agent standing in for the vendor's adapter), each approval confirmed with the
   passkey;
4. the work item is `done` and every run of it was placed on the person's runner on `subscription`;
5. the canary is found in NO store of the platform side, in none of the forms a store writes it: `docker
   inspect` and `docker logs` of every container of the project, the database dump (the platform's tables and
   Temporal's), the object store, the data directory outside the runner's own state, and everything the relay
   side kept (the relay's metadata, its logs, the CA's), the relay's side being, like the platform's, not the
   person's. The control: the canary IS in the runner's state and the agent held it in its environment.

The phone is `apps/web/e2e-relay/scenario-one.spec.ts`, run by Playwright from here
(`pnpm exec playwright test -c playwright.relay.config.ts`). The browser accepts the one certificate whose
key the test pinned after verifying, in Python, that it chains to the CA's root and that the relay's own
hostname is on it.

Two gates, each of which the CI job `scenario-one` sets and fails on a skip:

- `TRANIBOR_SCENARIO_ONE_BROWSER=1`: the phone's browser alone, with stubs behind the relay (Docker, Chromium
  and `pnpm install` in `apps/web`): the page is served over the edge's certificate, a passkey is made and
  used on the relay's name. If this is red, the full scenario's phone cannot be trusted.
- `TRANIBOR_SCENARIO_ONE=1`: the whole scenario. It also needs the bundle's images by digest in the CLI's
  release manifest (`tools/personal_install_check.py images` and `manifest`, on a Docker with the containerd
  image store) and `TRANIBOR_SCENARIO_ONE_CLI` naming the CLI (default `uv run tranibor`).

What it does NOT prove: Let's Encrypt (Pebble), a relay on port 443 or one that is not on this host, a real
phone, WebKit or a platform authenticator, a real vendor CLI or model, a runner on another machine, Windows
or macOS, nor that the CLI's own `relay enable` works against this relay (the pairing is driven here, as in
S89-43, because the CLI cannot be told the test CA); it drives the bundle's compose file with an override that
only joins the relay door's edge and the agent to the test network and hands them the test CAs. The ungated
tests below need no Docker and prove the pieces of this one.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import urllib.parse
from collections.abc import Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

from .test_relay_end_to_end import (
    CADDYFILE,
    COMPOSE,
    OWN_PORT,
    RELAY_DOMAIN,
    STUB,
    Phone,
    _caddy_image,
    _relay_image,
    bench,
    docker,
    eventually,
)

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "apps" / "web"
PROJECT = "tranibor-personal"
#: The relay door of the bundle listens on this port inside; the phone's name has none (443).
FULL = os.environ.get("TRANIBOR_SCENARIO_ONE") == "1"
BROWSER = os.environ.get("TRANIBOR_SCENARIO_ONE_BROWSER") == "1"
needs_the_browser = pytest.mark.skipif(
    not BROWSER, reason="needs Docker, Chromium and pnpm: TRANIBOR_SCENARIO_ONE_BROWSER=1 (the CI job)"
)
needs_the_bundle = pytest.mark.skipif(
    not FULL, reason="needs Docker, the bundle's images and Chromium: TRANIBOR_SCENARIO_ONE=1 (the CI job)"
)


def load(path: Path, name: str) -> ModuleType:
    """A module by its path (`tools` and `tests/e2e` are no packages of the import path)."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def check() -> ModuleType:
    """`tools/personal_install_check.py`: the scripted agent, the console as the owner, the manifest."""
    return sys.modules.get("personal_install_check") or load(
        ROOT / "tools" / "personal_install_check.py", "personal_install_check"
    )


def hunting() -> ModuleType:
    """S89-33's hunt: the forms a store writes a value in, and the search over them. Its module imports its
    neighbours by relative names, so `tests/e2e` is loaded as the package it is."""
    name = "scenario_one_e2e.test_subscription_never_reaches_platform"
    if name in sys.modules:
        return sys.modules[name]
    folder = ROOT / "tests" / "e2e"
    package = importlib.util.spec_from_file_location(
        "scenario_one_e2e", folder / "__init__.py", submodule_search_locations=[str(folder)]
    )
    assert package and package.loader
    parent = importlib.util.module_from_spec(package)
    sys.modules["scenario_one_e2e"] = parent
    package.loader.exec_module(parent)
    return importlib.import_module(name)


# ───────────────────────────── the canary ─────────────────────────────


def a_canary() -> str:
    """A subscription token of the vendor's shape (the runner refuses any other at `runner login`), made
    for this run, with `-` and `_` (what such a token's alphabet allows)."""
    seed = hashlib.sha256(os.urandom(16)).hexdigest()
    return "sk-ant-oat01-" + seed[:30] + "-" + seed[30:] + "_" + seed[::-1]


#: What the fake agent does in both of its stages: it reads the token from its own environment into a file
#: (the control: the agent held the canary), and writes what `personal-request`'s two stages ask.
def the_agents_script(probe: Path) -> dict[str, Any]:
    scenario: dict[str, Any] = json.loads(json.dumps(check().SCENARIO))
    scenario["turns"][0]["runs"] = [
        ["sh", "-c", 'printf %s "$CLAUDE_CODE_OAUTH_TOKEN" > "$1"', "sh", str(probe)]
    ]
    return scenario


# ───────────────────────────── the stores of the platform side ─────────────────────────────

#: The kinds of store the hunt must have read (and found something in), or a clean hunt means nothing.
REQUIRED_STORES = (
    "docker-inspect",
    "docker-logs",
    "database",
    "object-store",
    "data-directory",
    "relay-side",
)


#: A run of hex digits of even length, as a bytea is dumped (after its `\\x`).
HEX_TOKEN = re.compile(rb"(?:[0-9a-fA-F]{2}){16,}")


def assert_clean(canary: str, stores: Iterable[tuple[str, str, bytes]]) -> dict[str, int]:
    """Search every `(kind, name, bytes)` for the canary in every form; fail on a hit, and on a kind of store
    that was read empty or never read. The bytes searched, by kind."""
    hunt = hunting().Hunt(canary)
    for kind, name, data in stores:
        hunt.search_decoded(kind, name, data)
        # `pg_dumpall` writes a bytea column (Temporal's payloads) as `\\x<hex>`: search the hex's bytes too.
        for token in HEX_TOKEN.finditer(data):
            with contextlib.suppress(ValueError):
                hunt.search_decoded(kind, f"{name} (hex)", bytes.fromhex(token.group().decode()))
    assert hunt.found == [], f"the canary is on the platform side: {hunt.found}"
    missing = [kind for kind in REQUIRED_STORES if not hunt.stores.get(kind)]
    assert not missing, f"the hunt read nothing of {missing}: a clean answer from nothing proves nothing"
    return dict(hunt.stores)


def run(*argv: str, check_: bool = True, input_: bytes | None = None) -> bytes:
    done = subprocess.run(argv, capture_output=True, check=False, input=input_)
    if check_ and done.returncode != 0:
        raise AssertionError(f"{shlex.join(argv[:4])}… exited {done.returncode}: {done.stderr[-400:]!r}")
    return done.stdout + done.stderr


def platform_stores(project: str, data_dir: Path, runner_state: Path) -> Iterable[tuple[str, str, bytes]]:
    """What the platform side of the installation holds, read from the engine and the disk."""
    containers = run("docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}").split()
    assert containers, f"no container in the project {project}"
    for container in (c.decode() for c in containers):
        yield "docker-inspect", container, run("docker", "inspect", container)
        yield "docker-logs", container, run("docker", "logs", container, check_=False)
    database = next(
        (
            c.decode()
            for c in run(
                "docker",
                "ps",
                "-q",
                "--filter",
                f"label=com.docker.compose.project={project}",
                "--filter",
                "label=com.docker.compose.service=postgres",
            ).split()
        ),
        None,
    )
    assert database, "the installation's database is not running"
    # Every database of the server: the platform's and Temporal's (its payloads are in its own).
    yield "database", "pg_dumpall", run("docker", "exec", database, "pg_dumpall", "-U", "postgres")
    yield (
        "object-store",
        f"{project}_objectstore",
        run(
            "docker", "run", "--rm", "-v", f"{project}_objectstore:/data:ro", "alpine:3",
            "tar", "-cf", "-", "-C", "/data", ".",
        ),
    )  # fmt: skip
    for path in sorted(p for p in data_dir.rglob("*") if p.is_file()):
        if runner_state in path.parents or path.stat().st_size > 8_000_000:
            continue
        yield "data-directory", str(path.relative_to(data_dir)), path.read_bytes()


# ───────────────────────────── the compose override ─────────────────────────────


def an_override(network: str, own_ca: Path, minica: Path) -> dict[str, Any]:
    """The bundle's own compose file, joined to the test's network and given the test's two authorities:
    the relay door's edge trusts the CA that issues its certificate (Pebble), the agent trusts the relay's
    own host certificate and resolves its name. Nothing else changes (a test holds it)."""
    return {
        "services": {
            "edge-relay": {
                "environment": {"SSL_CERT_FILE": "/test-ca/pebble.pem"},
                "volumes": [f"{minica}:/test-ca/pebble.pem:ro"],
                "networks": {"bench": {}},
            },
            "relay-agent": {
                "environment": {"TRANIBOR_RELAY_AGENT_CA_FILE": "/test-ca/relay.pem"},
                "volumes": [f"{own_ca}:/test-ca/relay.pem:ro"],
                "networks": {"bench": {}},
            },
        },
        "networks": {"bench": {"external": True, "name": network}},
    }


# ───────────────────────────── the phone's browser ─────────────────────────────

PROBE = """<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">
<title>probe</title><button id=make>Make a passkey</button><button id=use>Use the passkey</button>
<p data-testid=result id=result></p>
<script>
let credential;
const challenge = () => crypto.getRandomValues(new Uint8Array(32));
document.getElementById('make').onclick = async () => {
  credential = await navigator.credentials.create({publicKey: {
    rp: {id: location.hostname, name: 'probe'}, challenge: challenge(),
    user: {id: new Uint8Array(8), name: 'probe', displayName: 'probe'},
    pubKeyCredParams: [{type: 'public-key', alg: -7}],
    authenticatorSelection: {residentKey: 'required', userVerification: 'required'}}});
  result.textContent = 'created';
};
document.getElementById('use').onclick = async () => {
  await navigator.credentials.get({publicKey: {rpId: location.hostname, challenge: challenge(),
    userVerification: 'required', allowCredentials: [{type: 'public-key', id: credential.rawId}]}});
  result.textContent = 'asserted';
};
</script>
"""

#: The stub behind the relay in the browser test: the console and the API of S89-43's, and a page that uses
#: WebAuthn on whatever name it is reached by.
PROBING_STUB = STUB.replace(
    "        def do_GET(self):\n",
    "        def do_GET(self):\n"
    "            if self.path == '/probe':\n"
    "                page = PROBE.encode()\n"
    "                self.send_response(200)\n"
    "                self.send_header('Content-Type', 'text/html')\n"
    "                self.send_header('Content-Length', str(len(page)))\n"
    "                self.end_headers()\n"
    "                self.wfile.write(page)\n"
    "                return\n",
).replace("import threading", f"PROBE = {PROBE!r}\nimport threading", 1)


def spki_pin(certificate_der: bytes) -> str:
    """What Chromium's `--ignore-certificate-errors-spki-list` takes: base64 of the SHA-256 of the key's
    SubjectPublicKeyInfo."""
    key = x509.load_der_x509_certificate(certificate_der).public_key()
    der = key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return base64.b64encode(hashlib.sha256(der).digest()).decode()


async def phone_run(spec: str, env: Mapping[str, str], log: Path, timeout: float = 1500) -> str:
    """One Playwright spec of `apps/web/e2e-relay`, its output kept in `log`. The output."""
    child = await asyncio.create_subprocess_exec(
        "pnpm", "exec", "playwright", "test", "-c", "playwright.relay.config.ts", f"e2e-relay/{spec}",
        cwd=WEB,
        env={**os.environ, **env},
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )  # fmt: skip
    out, _ = await asyncio.wait_for(child.communicate(), timeout)
    text = out.decode(errors="replace")
    log.write_text(text, encoding="utf-8")
    assert child.returncode == 0, f"the phone's {spec} failed:\n{text[-3000:]}"
    return text


async def served_certificate(world: dict[str, Any], hostname: str) -> tuple[bytes, str]:
    """The leaf the relay's listener serves for `hostname`, verified against the CA's root by a TLS
    client that trusts nothing else, and the pin of its key."""
    tls, status, _, _ = await Phone(world["sni_port"], world["root"], hostname).get("/")
    assert status == 200
    der = tls.getpeercert(binary_form=True) or b""
    certificate = x509.load_der_x509_certificate(der)
    assert "Pebble" in certificate.issuer.rfc4514_string(), "the certificate is not the test CA's"
    names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert names.get_values_for_type(x509.DNSName) == [hostname]
    return der, spki_pin(der)


def phone_env(world: dict[str, Any], hostname: str, pin: str) -> dict[str, str]:
    return {
        "SCENARIO_HOST": hostname,
        "SCENARIO_RELAY_PORT": str(world["sni_port"]),
        "SCENARIO_SPKI": pin,
        "SCENARIO_ISSUER": "Pebble",
    }


async def pair_installation(world: dict[str, Any], volume: str) -> str:
    """`tranibor-relay agent pair` in the relay's image, into `volume` (the bundle's own agent state, when the
    bundle is the installation): the owner enters the code it shows at the relay's door. The id."""
    world["volumes"].append(volume)
    child = await asyncio.create_subprocess_exec(
        "docker", "run", "--rm", "--name", f"{world['network']}-pair", "--network", world["network"],
        "-v", f"{volume}:/var/lib/tranibor-relay-agent",
        "-v", f"{world['own_ca']}:/relay-ca.pem:ro",
        "-e", f"TRANIBOR_RELAY_AGENT_URL=https://{RELAY_DOMAIN}:{OWN_PORT}",
        "-e", "TRANIBOR_RELAY_AGENT_CA_FILE=/relay-ca.pem",
        _relay_image(), "agent", "pair",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )  # fmt: skip
    assert child.stdout is not None
    paired: dict[str, Any] | None = None
    approve = (
        "import socket,sys;s=socket.create_connection(('127.0.0.1',9999));"
        "s.sendall(('approve '+sys.argv[1]+'\\n').encode());print(s.makefile().readline().strip())"
    )
    async with asyncio.timeout(90):
        async for raw in child.stdout:
            event = json.loads(raw)
            if event["event"] == "code":
                done = await docker(
                    "exec", world["relay_container"], "python", "-c", approve, event["user_code"]
                )
                assert done.out.startswith("approved "), done
            elif event["event"] == "paired":
                paired = event
    assert await child.wait() == 0 and paired is not None
    return str(paired["id"])


# ───────────────────────────── the browser alone, behind stubs ─────────────────────────────


@needs_the_browser
async def test_a_phone_uses_a_passkey_on_the_relays_name_over_the_edges_certificate(
    tmp_path: Path,
) -> None:
    async with bench(tmp_path) as world:
        start, network, image = world["start"], world["network"], _relay_image()
        relay_id = await pair_installation(world, f"{network}-agent-state")
        hostname = f"{relay_id}.{RELAY_DOMAIN}"
        await start("stubs", "--network-alias", "api", "--network-alias", "web", "--entrypoint", "python",
                    image, "-c", PROBING_STUB)  # fmt: skip
        await start(
            "edge",
            "--network-alias", "edge",
            "--ip", world["edge_address"],
            "-v", f"{CADDYFILE}:/etc/caddy/Caddyfile:ro",
            "-v", f"{world['minica']}:/pebble-ca.pem:ro",
            "-e", "SSL_CERT_FILE=/pebble-ca.pem",
            "-e", f"TRANIBOR_RELAY_HOST={hostname}",
            "-e", f"TRANIBOR_RELAY_EDGE_ADDRESS={world['edge_address']}",
            "-e", "TRANIBOR_RELAY_ACME_CA=https://pebble:14000/dir",
            _caddy_image(),
        )  # fmt: skip
        await start(
            "agent",
            "-v", f"{network}-agent-state:/var/lib/tranibor-relay-agent",
            "-v", f"{world['own_ca']}:/relay-ca.pem:ro",
            "-e", f"TRANIBOR_RELAY_AGENT_URL=https://{RELAY_DOMAIN}:{OWN_PORT}",
            "-e", "TRANIBOR_RELAY_AGENT_CA_FILE=/relay-ca.pem",
            "-e", "TRANIBOR_RELAY_AGENT_TARGET=edge:8443",
            image, "agent", "run",
        )  # fmt: skip

        async def issued() -> bool:
            listing = f"ls /data/caddy/certificates/*/{hostname}/{hostname}.crt"
            return (await docker("exec", f"{network}-edge", "sh", "-c", listing, check=False)).code == 0

        await eventually(issued, timeout=150, what="the edge obtaining its certificate", every=1)
        _, pin = await served_certificate(world, hostname)
        await phone_run(
            "webauthn-through-relay.spec.ts", phone_env(world, hostname, pin), tmp_path / "phone.log", 300
        )


# ───────────────────────────── the whole scenario ─────────────────────────────


def cli(
    args: Iterable[str],
    data_dir: Path,
    *rest: str,
    env: Mapping[str, str],
    stdin: str | None = None,
    timeout: float = 1500.0,
) -> Any:
    return check().cli(
        shlex.split(os.environ.get("TRANIBOR_SCENARIO_ONE_CLI", "uv run tranibor")),
        data_dir,
        *args,
        *rest,
        env=env,
        stdin=stdin,
        timeout=timeout,
    )


@needs_the_bundle
async def test_a_phone_through_the_relay_files_a_request_the_runner_does_it_and_the_canary_stays_home(
    tmp_path: Path,
) -> None:
    from tranibor_cli.local import engine as engines
    from tranibor_cli.local.paths import Layout, read_settings, write_settings

    mine = check()
    canary = a_canary()
    data_dir, probe = tmp_path / "data", tmp_path / "agent-held-this"
    shims = tmp_path / "agent"
    mine.agent_shim(shims, the_agents_script(probe))
    env = {**os.environ, "PATH": f"{shims}{os.pathsep}{os.environ.get('PATH', '')}"}
    env.pop("TRANIBOR_VERSION", None)
    layout = Layout(data_dir.resolve())

    # 1. The person's computer: the bundle, its runner, the canary as its subscription.
    mine.must(
        cli(["init", "--email", "owner@personal.invalid", "--port", "8710"], data_dir, env=env),
        "`local init`",
    )
    done = await asyncio.to_thread(cli, ["up"], data_dir, env=env)
    mine.must(done, "`local up`")
    mine.must(
        await asyncio.to_thread(cli, ["runner", "login", "claude"], data_dir, env=env, stdin=canary + "\n"),
        "`runner login`",
    )

    async with bench(tmp_path) as world:
        network = world["network"]
        # 2. The relay: the installation's agent paired into the bundle's own state volume, the settings
        #    `relay enable` writes, the stack recreated with the relay profile and the test's override.
        relay_id = await pair_installation(world, f"{PROJECT}_relay-agent-state")
        hostname = f"{relay_id}.{RELAY_DOMAIN}"
        engine = engines.find()
        settings = replace(
            read_settings(layout), relay_url=f"https://{RELAY_DOMAIN}:{OWN_PORT}", relay_hostname=hostname
        )
        write_settings(layout, settings)
        override = tmp_path / "override.yaml"
        override.write_text(
            yaml.safe_dump(an_override(network, world["own_ca"], world["minica"])), encoding="utf-8"
        )
        compose_env = engines.environment(layout, settings, engine) | {
            "TRANIBOR_RELAY_ACME_CA": "https://pebble:14000/dir"
        }
        argv = [
            *engines.compose_args(engine, layout, settings),
            "-f",
            str(override),
            "up",
            "-d",
            "--wait",
            "--wait-timeout",
            "300",
        ]
        up = await asyncio.to_thread(
            subprocess.run, argv, env=compose_env, capture_output=True, text=True, check=False
        )
        assert up.returncode == 0, up.stderr[-1500:]

        async def issued() -> bool:
            listing = f"ls /data/caddy/certificates/*/{hostname}/{hostname}.crt"
            edge = run(
                "docker", "ps", "-q",
                "--filter", f"label=com.docker.compose.project={PROJECT}",
                "--filter", "label=com.docker.compose.service=edge-relay",
            ).decode().split()  # fmt: skip
            return bool(edge) and (await docker("exec", edge[0], "sh", "-c", listing, check=False)).code == 0

        await eventually(
            issued, timeout=240, what="the bundle's edge obtaining its certificate through the relay", every=2
        )
        _, pin = await served_certificate(world, hostname)

        # 3. The owner, on the loopback door: a fresh sign-in, the organisation asking for an authentication
        #    under a minute old to approve, and the pairing link for the phone.
        port = mine.port_of(data_dir)
        console = mine.Console(f"http://127.0.0.1:{port}")

        def ticket() -> str:
            return str(
                mine.ticket_from(
                    shlex.split(os.environ.get("TRANIBOR_SCENARIO_ONE_CLI", "uv run tranibor")), data_dir
                )
            )

        me = mine.sign_in(console, ticket())
        space = mine.personal_space(me)
        status, body = console.request(
            "PUT", f"/api/v1/orgs/{space.split(':')[0]}/security", {"approval_freshness_s": 60}
        )
        assert status == 200, (status, body)
        status, pairing = console.post("/api/v1/me/device-pairings")
        assert status == 201, (status, pairing)
        assert pairing["url"].startswith(f"https://{hostname}/pair#"), pairing["url"]

        # 4. The phone.
        title = f"Plan the team offsite {relay_id}"
        logged = await phone_run(
            "scenario-one.spec.ts",
            phone_env(world, hostname, pin)
            | {
                "SCENARIO_PAIRING_URL": pairing["url"],
                "SCENARIO_PROJECT": space,
                "SCENARIO_TITLE": title,
                "SCENARIO_STALE_S": "65",
            },
            tmp_path / "phone.log",
        )
        item = re.search(r"SCENARIO_ITEM=(\S+)", logged)
        assert item, "the phone did not say which work item it finished"

        # 5. The platform says done, and every run was on the person's runner and subscription.
        owner = mine.sign_in(console, ticket())
        assert owner["id"] == me["id"]
        status, state = console.get(f"/api/v1/work-items/{item.group(1)}")
        assert status == 200 and state["state"] == "done", state
        assert mine.check_runs(console, item.group(1)) >= 2, "the runner made the brief and the deliverable"

        # 6. The canary: held by the runner and by the agent, found nowhere on the platform's side.
        assert probe.read_text(encoding="utf-8") == canary, (
            "the agent did not hold the canary: the hunt would prove nothing"
        )
        runner_state = layout.runner_state
        held = b"".join(p.read_bytes() for p in runner_state.rglob("*") if p.is_file())
        assert canary.encode() in held, (
            "the runner's own state does not hold the canary: nothing was logged in"
        )

        def relay_side() -> Iterable[tuple[str, str, bytes]]:
            for name in (f"{network}-relay", f"{network}-pebble", f"{network}-dns"):
                yield "relay-side", f"{name} logs", run("docker", "logs", name, check_=False)
            yield (
                "relay-side",
                "metadata",
                run("docker", "exec", f"{network}-relay", "cat", "/var/lib/tranibor-relay/metadata.jsonl"),
            )

        stores = list(platform_stores(PROJECT, layout.root, runner_state)) + list(relay_side())
        sizes = await asyncio.to_thread(assert_clean, canary, stores)
        assert all(sizes[kind] > 0 for kind in REQUIRED_STORES), sizes
        await asyncio.to_thread(cli, ["down"], data_dir, env=env)


# ───────────────────────────── what needs no Docker ─────────────────────────────


def test_a_canary_has_the_vendors_shape_and_its_forms_differ() -> None:
    canary = a_canary()
    assert re.fullmatch(r"sk-ant-oat01-[0-9a-f]{30}-[0-9a-f]{34}_[0-9a-f]{64}", canary)
    assert a_canary() != canary
    forms = hunting().forms_of(canary)
    # `-` and `_` are unreserved in a URL: only the base64 forms differ from the clear one, and they do.
    assert urllib.parse.unquote(forms["url"].decode()) == canary
    assert all(form != forms["clear"] for label, form in forms.items() if label.startswith("base64"))
    assert forms["clear"] == canary.encode()


def test_the_hunt_finds_the_canary_in_each_kind_of_store_and_refuses_to_pass_on_nothing() -> None:
    canary = a_canary()
    assert REQUIRED_STORES == (
        "docker-inspect", "docker-logs", "database", "object-store", "data-directory", "relay-side",
    )  # fmt: skip
    clean = [(kind, "a", b"nothing of the person's here") for kind in REQUIRED_STORES]
    assert set(assert_clean(canary, clean)) == set(REQUIRED_STORES)
    for kind in REQUIRED_STORES:
        planted = [*clean, (kind, "b", f'{{"env": ["TOKEN={canary}"]}}'.encode())]
        with pytest.raises(AssertionError, match="on the platform side"):
            assert_clean(canary, planted)
    encoded = base64.b64encode(b"x" + canary.encode())
    with pytest.raises(AssertionError, match="on the platform side"):
        assert_clean(canary, [*clean, ("database", "payload", encoded)])
    for kind in REQUIRED_STORES:
        without = [entry for entry in clean if entry[0] != kind]
        with pytest.raises(AssertionError, match="read nothing"):
            assert_clean(canary, without)
    # A bytea column, as `pg_dumpall` writes it, of the clear value and of JSON holding it as base64.
    for payload in (
        canary.encode(),
        json.dumps({"data": base64.b64encode(canary.encode()).decode()}).encode(),
    ):
        dump = b"COPY history_node (data) FROM stdin;\n\\\\x" + payload.hex().encode() + b"\n\\.\n"
        with pytest.raises(AssertionError, match="on the platform side"):
            assert_clean(canary, [*clean, ("database", "pg_dumpall", dump)])
    # A near miss is not the canary.
    assert assert_clean(canary, [*clean, ("database", "near", canary[:-1].encode())])


class _Runs:
    def __init__(self, status: int, items: list[dict[str, object]]) -> None:
        self.answer = (status, {"items": items})

    def get(self, path: str) -> tuple[int, object]:
        return self.answer


def test_the_runs_check_demands_the_owners_runner_and_subscription_on_every_run() -> None:
    mine = check()
    good = {"executed_at": "outpost:abc", "credential": "subscription"}
    assert mine.check_runs(_Runs(200, [good, good]), "i") == 2  # type: ignore[arg-type]
    for bad in (
        {"executed_at": "platform", "credential": "subscription"},
        {"executed_at": "outpost:abc", "credential": "platform"},
        {"executed_at": None, "credential": "subscription"},
    ):
        with pytest.raises(mine.CheckError):
            mine.check_runs(_Runs(200, [good, bad]), "i")  # type: ignore[arg-type]
    for empty in (_Runs(200, []), _Runs(500, [good])):
        with pytest.raises(mine.CheckError):
            mine.check_runs(empty, "i")  # type: ignore[arg-type]


def test_the_agents_script_reads_the_token_from_its_environment_and_keeps_the_workflows_outputs() -> None:
    script = the_agents_script(Path("/probe"))
    turn = script["turns"][0]
    assert turn["runs"] == [["sh", "-c", 'printf %s "$CLAUDE_CODE_OAUTH_TOKEN" > "$1"', "sh", "/probe"]]
    assert {"spec_markdown", "deliverable_markdown"} <= set(turn["result"]["outputs"])
    assert "runs" not in check().SCENARIO["turns"][0], "the shared scenario is not changed"


#: The one variable each joined service is given.
ADDED = {
    "edge-relay": {"SSL_CERT_FILE": "/test-ca/pebble.pem"},
    "relay-agent": {"TRANIBOR_RELAY_AGENT_CA_FILE": "/test-ca/relay.pem"},
}


def _compose_config(*files: Path, env: Mapping[str, str]) -> dict[str, Any]:
    argv = ["docker", "compose"]
    for each in files:
        argv += ["-f", str(each)]
    done = subprocess.run(
        [*argv, "--profile", "relay", "config", "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **env},
    )
    assert done.returncode == 0, done.stderr
    return dict(json.loads(done.stdout))


@pytest.mark.skipif(shutil.which("docker") is None, reason="needs the docker CLI and its compose plugin")
def test_the_override_joins_two_services_to_the_test_network_and_changes_nothing_else(tmp_path: Path) -> None:
    ca = tmp_path / "ca.pem"
    ca.write_text("x", encoding="utf-8")
    override = tmp_path / "override.yaml"
    override.write_text(yaml.safe_dump(an_override("relay-e2e-x", ca, ca)), encoding="utf-8")
    digest = "sha256:" + "0" * 64
    env = {
        "TRANIBOR_VERSION": "0.0.0",
        "TRANIBOR_DATA_DIR": str(tmp_path),
        "TRANIBOR_RELAY_URL": "https://relay.test:8443",
        "TRANIBOR_RELAY_HOST": "abcdefghijkl.relay.test",
        "TRANIBOR_RELAY_ACME_CA": "https://pebble:14000/dir",
        "TRANIBOR_OWNER_EMAIL": "owner@personal.invalid",
        **{
            name: digest if name.endswith("DIGEST") else "x"
            for name in re.findall(r"\$\{(TRANIBOR_[A-Z_]+)(?::\?|\})", COMPOSE.read_text(encoding="utf-8"))
            if name not in {"TRANIBOR_VERSION"}
        },
    }
    env["TRANIBOR_RELAY_URL"] = "https://relay.test:8443"
    plain = _compose_config(COMPOSE, env=env)
    joined = _compose_config(COMPOSE, override, env=env)
    for name in plain["services"]:
        before, after = plain["services"][name], joined["services"][name]
        if name in {"edge-relay", "relay-agent"}:
            assert set(after["networks"]) == set(before["networks"]) | {"bench"}
            for key in set(before) | set(after):
                if key not in {"networks", "environment", "volumes"}:
                    assert after.get(key) == before.get(key), f"{name}: the override changed {key}"
            assert after["environment"] == {**before["environment"], **ADDED[name]}
            assert len(after["volumes"]) == len(before.get("volumes", [])) + 1
        else:
            assert after == before, f"the override changed {name}"
    assert joined["networks"]["bench"]["name"] == "relay-e2e-x" and joined["networks"]["bench"]["external"]
    assert (
        "ports" not in joined["services"]["edge-relay"] and "ports" not in joined["services"]["relay-agent"]
    )


def _names_the_specs_read(*specs: str) -> set[str]:
    names: set[str] = set()
    for spec in specs:
        text = (WEB / "e2e-relay" / spec).read_text(encoding="utf-8")
        names |= set(re.findall(r'need\("(SCENARIO_[A-Z_]+)"\)', text))
    return names


def test_the_phones_specs_read_only_what_this_test_gives_them() -> None:
    gave = set(phone_env({"sni_port": 1}, "h", "p")) | {
        "SCENARIO_PAIRING_URL",
        "SCENARIO_PROJECT",
        "SCENARIO_TITLE",
        "SCENARIO_STALE_S",
    }
    config = (WEB / "playwright.relay.config.ts").read_text(encoding="utf-8")
    read = _names_the_specs_read("scenario-one.spec.ts", "webauthn-through-relay.spec.ts", "phone.ts")
    read |= set(re.findall(r'need\("(SCENARIO_[A-Z_]+)"\)', config))
    assert read <= gave, f"the specs read what nothing sets: {read - gave}"
    assert {"SCENARIO_HOST", "SCENARIO_RELAY_PORT", "SCENARIO_SPKI", "SCENARIO_ISSUER"} <= read


def test_the_probe_page_is_served_by_the_stub_and_the_stub_is_valid_python() -> None:
    compile(PROBING_STUB, "stub", "exec")
    assert "if self.path == '/probe'" in PROBING_STUB and "Make a passkey" in PROBING_STUB


def test_the_pin_is_the_hash_of_the_keys_subject_public_key_info() -> None:
    import datetime as dt

    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "x")])
    now = dt.datetime.now(dt.UTC)
    leaf = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(1).not_valid_before(now).not_valid_after(now + dt.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )  # fmt: skip
    spki = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    assert (
        spki_pin(leaf.public_bytes(serialization.Encoding.DER))
        == base64.b64encode(hashlib.sha256(spki).digest()).decode()
    )
