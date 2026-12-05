# SPDX-License-Identifier: Apache-2.0
"""S89-27's review: which network reaches which listener, with the bundle's own Caddy and Caddyfiles.

`test_personal_compose.py` reads the bundle's files; this runs its two edges as `compose.yaml` places them,
on throwaway networks, behind a stub that echoes what the API would receive, and connects from a container
on each network:

- from `runs`, where a run's agent is: the loopback door answers, and the relay listener is not there at
  all, so no PROXY header naming an address of the agent's choosing reaches it;
- from `relay`, where the relay agent is: `edge:8443` is the relay listener, which takes the phone's
  address from a PROXY v2 header and refuses a connection without one, answers 404 on what only the
  loopback door reaches, and the loopback listener is not there;
- from `platform`: the relay edge listens on nothing there, and its relay address is not routed.

A Caddy listens on every network its container joins: before the review the bundle ran one Caddy on
`platform`, `runs` and `relay`, and a container on `runs` got `X-Tranibor-Door: relay` with the address it
wrote in its PROXY header. Skipped where no Docker engine answers.
"""

from __future__ import annotations

import ipaddress
import json
import random
import re
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "deploy" / "personal"
#: The probe's interpreter, pinned as the supply-chain rule pins images (S80-04).
PROBE_IMAGE = "python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"
#: What the API and the console would receive: the door the edge set and the client address it forwarded.
UPSTREAM = """{
\tadmin off
\tauto_https off
}
:8000 {
\trespond "api door={header.X-Tranibor-Door} xff={header.X-Forwarded-For}"
}
:3000 {
\trespond "web door={header.X-Tranibor-Door} xff={header.X-Forwarded-For}"
}
"""
#: One request per case, from inside a network: a PROXY v2 header first when the case names an address,
#: then TLS when it asks for it, then `GET <path>` carrying a forged `X-Tranibor-Door: loopback`.
PROBE = r"""
import json, socket, ssl, struct, sys, time

def proxy_v2(source):
    body = socket.inet_aton(source) + socket.inet_aton("10.0.0.1") + struct.pack("!HH", 51234, 8443)
    return b"\r\n\r\n\x00\r\nQUIT\n" + bytes([0x21, 0x11]) + struct.pack("!H", len(body)) + body

def once(host, port, path, proxy, tls, timeout):
    sock = socket.create_connection((host, port), timeout=timeout)
    if proxy:
        sock.sendall(proxy_v2(proxy))
    if tls:
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        sock = context.wrap_socket(sock, server_hostname="relay.invalid")
    head = f"GET {path} HTTP/1.1\r\nHost: relay.invalid\r\nX-Tranibor-Door: loopback\r\n"
    sock.sendall((head + "Connection: close\r\n\r\n").encode())
    data = b""
    while chunk := sock.recv(65536):
        data += chunk
    head, _, body = data.decode(errors="replace").partition("\r\n\r\n")
    return {"status": int(head.split()[1]) if head else None, "body": body.strip()}

for case in json.loads(sys.argv[1]):
    deadline = time.monotonic() + (20 if case["wait"] else 0)
    while True:
        try:
            answer = once(*(case[k] for k in ("host", "port", "path", "proxy", "tls", "timeout")))
            break
        except OSError as error:
            answer = {"error": type(error).__name__}
            if time.monotonic() > deadline:
                break
            time.sleep(0.5)
    print(json.dumps({**case, **answer}), flush=True)
"""


def _docker(*arguments: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *arguments], check=check, capture_output=True, text=True, timeout=180)


def _bundle_services() -> dict[str, Any]:
    return dict(yaml.safe_load((BUNDLE / "compose.yaml").read_text(encoding="utf-8"))["services"])


def _caddyfile_of(service: dict[str, Any], tmp: Path) -> Path:
    """The bundle's Caddyfile for this edge. The relay edge's certificate comes from an ACME authority this
    test has none of (`tests/relay` proves that); here its `tls` block is Caddy's own internal one, so the
    listener answers and the routes under test are the bundle's."""
    (source,) = [v.split(":")[0] for v in service["volumes"] if isinstance(v, str) and ":/etc/caddy/" in v]
    text = (BUNDLE / source).read_text(encoding="utf-8")
    text = re.sub(r"\ttls \{\n\t\tissuer acme \{.*?\n\t\t\}\n\t\}\n", "\ttls internal\n", text, flags=re.S)
    out = tmp / f"{Path(source).name}.test"
    out.write_text(text, encoding="utf-8")
    return out


def _defaults(text: str) -> str:
    """A compose value with each `${NAME:-default}` taken at its default, as an unset variable leaves it."""
    return re.sub(r"\$\{[A-Za-z_][A-Za-z0-9_]*:-([^}]*)\}", r"\1", text)


def _start_edge(
    name: str, service: dict[str, Any], networks: dict[str, Any], address: str, container: str, tmp: Path
) -> None:
    """Start one of the bundle's edges as compose places it: its networks, its names and aliases on each,
    its fixed address on `relay` (the test's own subnet instead of the bundle's), its tmpfs and its
    environment, its Caddyfile."""
    raw = service["networks"]
    placed: dict[str, dict[str, Any]] = (
        {n: {} for n in raw} if isinstance(raw, list) else {n: dict(s or {}) for n, s in raw.items()}
    )
    fixed = {n for n, s in placed.items() if s.get("ipv4_address")}
    # The variable that gives Caddy the fixed address is spelt as the address is (one YAML anchor).
    spelt = {str(placed[n]["ipv4_address"]) for n in fixed}
    environment = {
        k: address if str(v) in spelt else _defaults(str(v))
        for k, v in (service.get("environment") or {}).items()
    }
    first, *others = placed
    assert first not in fixed, "the test gives a fixed address on a network the edge joins after its first"
    options = [f"--tmpfs={path}" for path in service.get("tmpfs") or []]
    options += [f"--env={k}={v}" for k, v in environment.items()]
    _docker(
        "create", "--name", container, *options,
        "--network", networks[first], "--network-alias", name,
        *(f"--network-alias={alias}" for alias in placed[first].get("aliases") or []),
        "-v", f"{_caddyfile_of(service, tmp)}:/etc/caddy/Caddyfile:ro", str(service["image"]),
    )  # fmt: skip
    for network in others:
        aliases = [name, *(placed[network].get("aliases") or [])]
        ip = ["--ip", address] if network in fixed else []
        _docker(
            "network", "connect", *ip, *(f"--alias={a}" for a in aliases), networks[network], container
        )  # fmt: skip
    _docker("start", container)


@pytest.fixture
def networks() -> Iterator[dict[str, Any]]:
    """Three throwaway networks shaped as the bundle's (the relay one internal, on a /29 of its own), their
    names, and the containers to remove with them."""
    if shutil.which("docker") is None or _docker("info", check=False).returncode:
        pytest.skip("no Docker engine here")
    suffix = uuid.uuid4().hex[:10]
    names = {n: f"tranibor-edge-test-{suffix}-{n}" for n in ("platform", "runs", "relay")}
    containers: list[str] = []
    try:
        _docker("network", "create", names["platform"])
        _docker("network", "create", "--internal", names["runs"])
        refusals = []
        for _ in range(8):
            subnet = ipaddress.ip_network(f"10.231.{random.randrange(256)}.{8 * random.randrange(32)}/29")
            made = _docker(
                "network", "create", "--internal", "--subnet", str(subnet), names["relay"], check=False
            )
            if made.returncode == 0:
                break
            refusals.append(made.stderr.strip())
        else:
            pytest.fail(f"no free /29 for the relay network: {refusals}")
        yield {**names, "subnet": str(subnet), "suffix": suffix, "containers": containers}
    finally:
        for container in containers:
            _docker("rm", "-f", container, check=False)
        for name in names.values():
            _docker("network", "rm", name, check=False)


@pytest.mark.integration
def test_each_door_is_reached_from_its_own_network_only(networks: dict[str, Any], tmp_path: Path) -> None:
    services = _bundle_services()
    edge, relay = services["edge"], services["edge-relay"]
    assert edge["image"] == relay["image"], "the two edges run one Caddy"
    caddy = str(edge["image"])
    address = str(next(ipaddress.ip_network(networks["subnet"]).hosts()) + 1)
    (tmp_path / "upstream.Caddyfile").write_text(UPSTREAM, encoding="utf-8")
    (tmp_path / "probe.py").write_text(PROBE, encoding="utf-8")
    name = f"tranibor-edge-test-{networks['suffix']}"
    containers: list[str] = networks["containers"]

    containers.append(f"{name}-upstream")
    _docker(
        "run", "-d", "--name", containers[-1], "--network", networks["platform"],
        "--network-alias", "api", "--network-alias", "web",
        "-v", f"{tmp_path / 'upstream.Caddyfile'}:/etc/caddy/Caddyfile:ro", caddy,
    )  # fmt: skip
    # The two edges, as compose.yaml places them: `edge` on `platform` and `runs`; `edge-relay` on
    # `platform` and, at its fixed address and by the name `edge`, on `relay`. The fixed address first.
    for service in ("edge-relay", "edge"):
        containers.append(f"{name}-{service}")
        _start_edge(service, services[service], networks, address, containers[-1], tmp_path)

    def probe(network: str, *cases: dict[str, Any]) -> list[dict[str, Any]]:
        filled = [{"proxy": None, "tls": False, "wait": False, "timeout": 3, **case} for case in cases]
        done = _docker(
            "run", "--rm", "--network", networks[network], "-v", f"{tmp_path}:/probe:ro",
            PROBE_IMAGE, "python", "-I", "/probe/probe.py", json.dumps(filled),
        )  # fmt: skip
        return [json.loads(line) for line in done.stdout.splitlines()]

    phone = "203.0.113.9"
    # From `runs`: the loopback door, and nothing of the relay listener.
    loopback, *relay_from_runs = probe(
        "runs",
        {"host": "edge", "port": 8080, "path": "/api/v1/me", "wait": True},
        {"host": "edge", "port": 8443, "path": "/api/v1/me", "proxy": "203.0.113.7", "tls": True},
        {"host": "edge-relay", "port": 8443, "path": "/api/v1/me", "proxy": "203.0.113.7", "tls": True},
        {"host": address, "port": 8443, "path": "/api/v1/me", "proxy": "203.0.113.7", "tls": True},
    )
    assert loopback["status"] == 200 and loopback["body"].startswith("api door=loopback xff="), loopback
    assert phone not in loopback["body"]
    for answer in relay_from_runs:
        assert not _answered(answer), f"a run reaches the relay listener: {answer}"

    # From `relay`: `edge:8443` is the relay listener, the phone's address its PROXY header's.
    through, *refused = probe(
        "relay",
        {"host": "edge", "port": 8443, "path": "/api/v1/me", "proxy": phone, "tls": True, "wait": True},
        {"host": "edge", "port": 8443, "path": "/api/v1/me", "tls": True},
        {"host": "edge", "port": 8080, "path": "/api/v1/internal/runs/r1/events"},
        *(
            {"host": "edge", "port": 8443, "path": path, "proxy": phone, "tls": True}
            for path in (
                "/api/v1/auth/owner",
                "/auth/owner",
                "/api/v1/internal/runs/r1/events",
                "/outposts/v1/poll",
            )
        ),
    )
    assert (through["status"], through["body"]) == (200, f"api door=relay xff={phone}"), through
    without_header, loopback_from_relay, *loopback_only = refused
    assert not _answered(without_header), f"no PROXY header, and yet an answer: {without_header}"
    assert not _answered(loopback_from_relay), (
        f"the relay agent reaches the loopback door: {loopback_from_relay}"
    )
    for answer in loopback_only:
        assert answer.get("status") == 404, answer

    # From `platform`: the relay edge listens on nothing there, and its relay address is not routed.
    for answer in probe(
        "platform",
        {"host": "edge-relay", "port": 8443, "path": "/api/v1/me", "proxy": phone, "tls": True},
        {"host": address, "port": 8443, "path": "/api/v1/me", "proxy": phone, "tls": True, "timeout": 2},
    ):
        assert not _answered(answer), f"a platform container reaches the relay listener: {answer}"


def _answered(answer: dict[str, Any]) -> bool:
    """Whether a probe got an HTTP answer: a refused, unreachable or reset connection gets none."""
    return answer.get("status") is not None
