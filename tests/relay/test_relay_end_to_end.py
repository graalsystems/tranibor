# SPDX-License-Identifier: Apache-2.0
"""A phone reaches an installation through a relay it cannot read, over a certificate the installation's own
edge obtained by ACME TLS-ALPN-01 (ADR 0244 §3, §5, §6, §11; S89-43).

Real parts, no mock of any of them: the relay (`tranibor_sni_relay`, in this process, on this host's
network), the installation's relay agent (`tranibor-relay agent pair` and `agent run`, in the relay's own
image), the installation's relay door (Caddy, the bundle's own `Caddyfile.relay`, unchanged), and a test
certificate authority (Pebble, with its challenge-test DNS). The console and the API behind the edge are
two stub servers: this file proves the road to them, not them.

What is proved, in order:

1. the agent pairs through the relay's pairing door: the owner enters the code it showed, the relay draws
   the id, the agent keeps it;
2. the edge obtains `<id>.<relay-domain>` from the CA over TLS-ALPN-01: the CA's validation connection
   crosses the relay and the agent like any phone's (the relay's metadata lines show it before any phone
   connected), and the certificate is issued to a key made at the edge;
3. a phone connecting through the relay sees that certificate and verifies it against the CA; the console and
   the API answer through it; the API sees the phone's address (the PROXY header the agent wrote);
4. `/api/v1/internal`, `/outposts`, `/api/v1/auth/owner` and `/auth/owner` answer 404 on that listener, in
   any case of letters, and nothing reached the stubs for them (ADR 0244 §11);
5. the relay logged one metadata line per connection and not one byte of what the phone asked.

Needs Docker, and runs only where `TRANIBOR_RELAY_E2E=1` (the CI job `relay-e2e`, which fails on a skip):
the images are Pebble's, Caddy's (the bundle's digest) and the relay's own (`TRANIBOR_RELAY_E2E_IMAGE`,
built from `docker/relay.Dockerfile`; built here when it is not named and not present).

It does NOT prove: Let's Encrypt itself (Pebble, which differs in rate limits and in validation timing), a
relay on port 443, a phone's network or browser, or DNS beyond a test resolver.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import json
import os
import random
import re
import ssl
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

ROOT = Path(__file__).resolve().parents[2]
CADDYFILE = ROOT / "deploy" / "personal" / "Caddyfile.relay"
COMPOSE = ROOT / "deploy" / "personal" / "compose.yaml"
#: The relay's name and the domain of its installations: `<id>.relay.test`, resolved by the test's DNS.
RELAY_DOMAIN = "relay.test"
OWNER = "owner@example.test"
PEBBLE = "ghcr.io/letsencrypt/pebble@sha256:0c81f05db371f436c97fb894bd6d2ab8fc9c8e2ce40f8bef8a8e15941bcd75ef"
CHALLTESTSRV = (
    "ghcr.io/letsencrypt/pebble-challtestsrv@"
    "sha256:0152c8cb506e2ecba2900ed47d23932e27e3e6575a7d2c8ef93c7719ee3dea4c"
)
#: A phone's requests, with what each answers on the relay listener.
INTERNAL_PATHS = (
    "/api/v1/internal/runs/r1/events",
    "/Api/V1/Internal/runs/r1/events",
    "/outposts/v1/poll",
    "/OUTPOSTS/v1/poll",
    "/api/v1/auth/owner",
    "/API/v1/Auth/Owner",
    "/auth/owner",
)
SECRET_PATH = "/api/v1/me?secret=the-phone-asked-this-and-the-relay-must-not-know"

pytestmark = pytest.mark.skipif(
    os.environ.get("TRANIBOR_RELAY_E2E") != "1",
    reason="needs Docker, Pebble and Caddy: TRANIBOR_RELAY_E2E=1 (the CI job relay-e2e)",
)

STUB = """
import http.server, json, sys
def make(name, port):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen = {"service": name, "path": self.path, "door": self.headers.get("X-Tranibor-Door"),
                    "xff": self.headers.get("X-Forwarded-For")}
            body = json.dumps(seen).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *args): pass
    return http.server.ThreadingHTTPServer(("0.0.0.0", port), H)
import threading
threading.Thread(target=make("web", 3000).serve_forever, daemon=True).start()
make("api", 8000).serve_forever()
"""


# ───────────────────────────── Docker, asynchronously ─────────────────────────────


@dataclass(frozen=True)
class Ran:
    code: int
    out: str
    err: str


async def docker(*args: str, check: bool = True, input_: bytes | None = None) -> Ran:
    """One `docker` call, without blocking the loop."""
    child = await asyncio.create_subprocess_exec(
        "docker",
        *args,
        stdin=asyncio.subprocess.PIPE if input_ is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await child.communicate(input_)
    result = Ran(child.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace"))
    if check and result.code != 0:
        raise AssertionError(f"docker {' '.join(args[:3])}… exited {result.code}: {result.err.strip()}")
    return result


async def eventually(condition: Any, *, timeout: float, what: str, every: float = 0.5) -> Any:
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        found = await condition()
        if found:
            return found
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"{what}: not within {timeout:.0f}s")
        await asyncio.sleep(every)


def _caddy_image() -> str:
    """Caddy at the digest the bundle pins: the edge under test is the bundle's, not another."""
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    return str(services["edge-relay"]["image"])


def _relay_image() -> str:
    return os.environ.get("TRANIBOR_RELAY_E2E_IMAGE", "tranibor-relay:e2e")


async def _ensure_images() -> None:
    for image in (PEBBLE, CHALLTESTSRV, _caddy_image(), "alpine:3"):
        if (await docker("image", "inspect", image, check=False)).code != 0:
            await docker("pull", "--quiet", image)
    if (await docker("image", "inspect", _relay_image(), check=False)).code != 0:
        assert "TRANIBOR_RELAY_E2E_IMAGE" not in os.environ, "the named relay image is not there"
        await docker(
            "build",
            "--quiet",
            "-f",
            str(ROOT / "docker" / "relay.Dockerfile"),
            "-t",
            _relay_image(),
            str(ROOT),
        )


# ───────────────────────────── certificates of the test's own ─────────────────────────────


def _relay_own_host_certificate(folder: Path) -> tuple[Path, Path, Path]:
    """A CA and the relay's own host's certificate for `relay.test`: what the agent's container is given to
    trust (`TRANIBOR_RELAY_AGENT_CA_FILE`), as a company's relay would hand its own."""
    ca_key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "relay e2e own-host CA")])
    now = dt.datetime.now(dt.UTC)
    ca = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    key = ec.generate_private_key(ec.SECP256R1())
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, RELAY_DOMAIN)]))
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(RELAY_DOMAIN)]), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    paths = (folder / "relay-ca.pem", folder / "relay-own.crt", folder / "relay-own.key")
    paths[0].write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    paths[1].write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    paths[2].write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    return paths


# ───────────────────────────── the bench ─────────────────────────────

#: The relay's ports inside its container: the SNI listener (Pebble validates here, the phone connects here)
#: and the own host the agent dials.
SNI_PORT, OWN_PORT = 9443, 8443
RELAY_DOOR = Path(__file__).with_name("relay_with_a_door.py")


@contextlib.asynccontextmanager
async def bench(tmp_path: Path) -> AsyncIterator[dict[str, Any]]:
    """The relay, Pebble and its DNS, on a Docker network of their own; torn down whatever happens.

    Everything but the phone runs in a container of that network, so the test needs no route from a
    container to the machine that runs it (which Docker Desktop, Podman and a CI runner each give
    differently): the phone reaches the relay by the port Docker publishes on 127.0.0.1."""
    await _ensure_images()
    run_id = uuid.uuid4().hex[:8]
    network = f"relay-e2e-{run_id}"
    created: list[str] = []
    volumes: list[str] = []
    third = random.randint(100, 200)
    subnet, edge_address, relay_address = f"10.231.{third}.0/24", f"10.231.{third}.2", f"10.231.{third}.3"
    own_ca, own_crt, own_key = _relay_own_host_certificate(tmp_path)

    async def start(name: str, *args: str) -> str:
        await docker("run", "-d", "--name", f"{network}-{name}", "--network", network, *args)
        created.append(f"{network}-{name}")
        return f"{network}-{name}"

    try:
        await docker("network", "create", "--subnet", subnet, "--ip-range", f"10.231.{third}.128/25", network)
        # Pebble: its own configuration, with the validation port the relay's SNI listener is on.
        holder = (await docker("create", PEBBLE)).out.strip()
        try:
            await docker("cp", f"{holder}:/test", str(tmp_path / "pebble"))
        finally:
            await docker("rm", holder, check=False)
        config_path = tmp_path / "pebble" / "config" / "pebble-config.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["pebble"]["tlsPort"] = SNI_PORT
        config_path.write_text(json.dumps(config), encoding="utf-8")
        # Every name resolves to the relay: it is the one address of the installations, as a wildcard
        # record points `*.<relay-domain>` at it. (IPv6 answers are the same address, mapped.)
        await start(
            "dns", CHALLTESTSRV,
            "-defaultIPv4", relay_address, "-defaultIPv6", f"::ffff:{relay_address}",
            "-http01", "", "-https01", "", "-tlsalpn01", "", "-doh", "",
        )  # fmt: skip
        await start(
            "pebble",
            "--network-alias", "pebble",
            "-p", "127.0.0.1::15000",
            "-v", f"{tmp_path / 'pebble' / 'config'}:/cfg:ro",
            "-e", "PEBBLE_VA_NOSLEEP=1",
            PEBBLE, "-config", "/cfg/pebble-config.json", "-dnsserver", f"{network}-dns:8053",
        )  # fmt: skip
        os.chmod(tmp_path, 0o755)  # the relay's user reads what is mounted from here
        for each in (own_ca, own_crt, own_key, RELAY_DOOR):
            each.chmod(0o644)
        await start(
            "relay",
            "--network-alias", RELAY_DOMAIN,
            "--ip", relay_address,
            "-p", f"127.0.0.1::{SNI_PORT}",
            "-v", f"{own_crt}:/tls/own.crt:ro", "-v", f"{own_key}:/tls/own.key:ro",
            "-v", f"{RELAY_DOOR}:/door/relay_with_a_door.py:ro",
            "-e", f"TRANIBOR_RELAY_DOMAIN={RELAY_DOMAIN}",
            "-e", "TRANIBOR_RELAY_RETENTION_DAYS=1",
            "-e", f"TRANIBOR_RELAY_OWN_HOST={RELAY_DOMAIN}",
            "-e", "TRANIBOR_RELAY_OWN_TLS_CERT_FILE=/tls/own.crt",
            "-e", "TRANIBOR_RELAY_OWN_TLS_KEY_FILE=/tls/own.key",
            "--entrypoint", "python", _relay_image(), "/door/relay_with_a_door.py",
        )  # fmt: skip
        sni_port = (
            (await docker("port", f"{network}-relay", f"{SNI_PORT}/tcp")).out.splitlines()[0].split(":")[-1]
        )
        mapped = (await docker("port", f"{network}-pebble", "15000/tcp")).out.splitlines()[0].split(":")[-1]
        minica = tmp_path / "pebble" / "certs" / "pebble.minica.pem"
        management = ssl.create_default_context(cafile=str(minica))

        async def roots() -> bytes | None:
            try:
                async with httpx.AsyncClient(verify=management, timeout=3) as client:
                    answer = await client.get(f"https://localhost:{mapped.strip()}/roots/0")
            except httpx.HTTPError:
                return None
            return answer.content if answer.status_code == 200 else None

        root = await eventually(roots, timeout=60, what="Pebble answering its management interface")
        yield {
            "network": network,
            "edge_address": edge_address,
            "root": root,
            "minica": minica,
            "own_ca": own_ca,
            "start": start,
            "volumes": volumes,
            "sni_port": int(sni_port),
            "relay_container": f"{network}-relay",
        }
    finally:
        for name in reversed(created):
            if os.environ.get("TRANIBOR_RELAY_E2E_LOGS"):
                logs = await docker("logs", "--tail", "60", name, check=False)
                print(f"--- {name}\n{logs.out}{logs.err}")
            await docker("rm", "-f", name, check=False)
        for volume in volumes:
            await docker("volume", "rm", "-f", volume, check=False)
        await docker("network", "rm", network, check=False)


async def _approve(world: dict[str, Any], user_code: str) -> None:
    """The owner enters `user_code` in their relay account (here: the test's door on the relay)."""
    script = (
        "import socket,sys;s=socket.create_connection(('127.0.0.1',9999));"
        "s.sendall(('approve '+sys.argv[1]+'\\n').encode());print(s.makefile().readline().strip())"
    )
    answer = await docker("exec", world["relay_container"], "python", "-c", script, user_code)
    assert answer.out.startswith("approved "), answer


async def _lines(world: dict[str, Any]) -> list[dict[str, Any]]:
    """The relay's metadata lines, read from its container."""
    done = await docker("exec", world["relay_container"], "cat", "/var/lib/tranibor-relay/metadata.jsonl")
    return [json.loads(line) for line in done.out.splitlines() if line]


async def _pair(world: dict[str, Any], capture: list[str]) -> str:
    """`tranibor-relay agent pair` in the relay's image: the owner enters the code it prints. The id."""
    volume = f"{world['network']}-agent-state"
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
    async with asyncio.timeout(90):
        async for raw in child.stdout:
            event = json.loads(raw)
            capture.append(raw.decode())
            if event["event"] == "code":
                await _approve(world, event["user_code"])
            elif event["event"] == "paired":
                paired = event
    assert await child.wait() == 0 and paired is not None, capture
    assert paired["hostname"] == f"{paired['id']}.{RELAY_DOMAIN}"
    return str(paired["id"])


class Phone:
    """A phone: a TLS client that trusts the test CA's root and nothing else, connecting to the relay."""

    def __init__(self, port: int, root: bytes, hostname: str) -> None:
        self.port, self.hostname = port, hostname
        self.context = ssl.create_default_context(cadata=root.decode())
        self.context.set_alpn_protocols(["http/1.1"])

    async def get(self, path: str) -> tuple[ssl.SSLObject, int, dict[str, str], bytes]:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", self.port, ssl=self.context, server_hostname=self.hostname),
            10,
        )
        try:
            tls = writer.get_extra_info("ssl_object")
            writer.write(
                f"GET {path} HTTP/1.1\r\nHost: {self.hostname}\r\nConnection: close\r\n\r\n".encode()
            )
            await writer.drain()
            raw = await asyncio.wait_for(reader.read(), 10)
        finally:
            writer.close()
        head, _, body = raw.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        status = int(lines[0].split(" ")[1])
        headers = {k.lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:])}
        return tls, status, headers, body


async def test_a_phone_reaches_the_installation_through_a_relay_over_a_certificate_the_edge_obtained(
    tmp_path: Path,
) -> None:
    async with bench(tmp_path) as world:
        start = world["start"]
        network, image = world["network"], _relay_image()
        shown: list[str] = []

        # 1. The pairing: the agent made its key and the relay drew the id.
        relay_id = await _pair(world, shown)
        hostname = f"{relay_id}.{RELAY_DOMAIN}"
        assert re.fullmatch(r"[a-z2-7]{12}", relay_id)
        assert json.loads(shown[0])["event"] == "code" and json.loads(shown[-1])["id"] == relay_id

        # The installation: the console and the API (stubs), the bundle's own relay door, the agent.
        await start(
            "stubs",
            "--network-alias",
            "api",
            "--network-alias",
            "web",
            "--entrypoint",
            "python",
            image,
            "-c",
            STUB,
        )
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

        async def connected() -> bool:
            done = await docker("exec", f"{network}-agent", "tranibor-relay", "agent", "status", check=False)
            return done.code == 0

        await eventually(
            connected, timeout=60, what="the agent's control session (the bundle's own healthcheck)"
        )

        # 2. The certificate: the edge obtained it, by a validation connection that crossed the relay and
        #    the agent, before any phone connected.
        async def issued() -> bool:
            listing = f"ls /data/caddy/certificates/*/{hostname}/{hostname}.crt"
            return (await docker("exec", f"{network}-edge", "sh", "-c", listing, check=False)).code == 0

        await eventually(
            issued, timeout=150, what="the edge obtaining its certificate through the relay", every=1
        )
        pebble = (
            await docker(
                "inspect",
                "-f",
                '{{(index .NetworkSettings.Networks "' + network + '").IPAddress}}',
                f"{network}-pebble",
            )
        ).out.strip()
        before = await _lines(world)
        validations = [line["client_ip"] for line in before if line["install_id"] == relay_id]
        assert validations and set(validations) == {pebble}, (
            "connections crossed the relay for this installation before any phone did, all from the CA: its "
            "validation (Pebble validates from several vantage points, so more than one)"
        )

        # 3. What the phone sees, and what answers.
        phone = Phone(world["sni_port"], world["root"], hostname)
        tls, status, _, body = await phone.get("/")
        assert status == 200 and json.loads(body)["service"] == "web", "the console answers through the relay"
        assert json.loads(body)["door"] == "relay", "the edge says which door, over whatever the client sent"
        certificate = x509.load_der_x509_certificate(tls.getpeercert(binary_form=True) or b"")
        names = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        assert names.get_values_for_type(x509.DNSName) == [hostname]
        assert "Pebble" in certificate.issuer.rfc4514_string(), (
            "issued by the test CA, which the phone trusts"
        )
        edge_key = (
            await docker(
                "exec",
                f"{network}-edge",
                "sh",
                "-c",
                f"cat /data/caddy/certificates/*/{hostname}/{hostname}.key",
            )
        ).out
        held = serialization.load_pem_private_key(edge_key.encode(), password=None)
        assert isinstance(held, ec.EllipticCurvePrivateKey)
        der = (serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        assert held.public_key().public_bytes(*der) == certificate.public_key().public_bytes(*der), (
            "the certificate was issued to the key the edge made, and holds"
        )

        _, status, _, body = await phone.get("/api/v1/me?x=1")
        api = json.loads(body)
        assert status == 200 and api["service"] == "api"
        seen = {line["client_ip"] for line in await _lines(world)}
        assert api["xff"] in seen and api["xff"] != pebble, (
            "the API sees the phone's address, the one the relay saw: the agent wrote it in a PROXY v2 "
            "header and the edge read it (not the agent's own, nor the edge's)"
        )

        # 4. What only the loopback door reaches answers 404 here, whatever the letters.
        for path in INTERNAL_PATHS:
            _, status, _, body = await phone.get(path)
            assert status == 404 and b"service" not in body, f"{path} reached an upstream through the relay"

        # 5. The relay saw connections and ciphertext: a line each, and no byte of the phone's request.
        await phone.get(SECRET_PATH)

        async def all_lines() -> bool:
            return len(await _lines(world)) >= len(before) + 2 + len(INTERNAL_PATHS) + 1

        await eventually(all_lines, timeout=15, what="a metadata line for each connection")
        raw = (
            await docker("exec", world["relay_container"], "cat", "/var/lib/tranibor-relay/metadata.jsonl")
        ).out
        for needle in ("the-phone-asked", "api/v1/me", "outposts", "auth/owner", "GET ", "Host:", "x=1"):
            assert needle not in raw, f"the relay's log holds {needle!r}"
