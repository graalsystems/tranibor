"""The nightly's egress proof (`tests/cluster/test_egress_proxy.py`) judges the proxy, not the domain.

It asks api.github.com through the project's proxy. GitHub answers 403 to a hosted runner's shared
address once its anonymous rate limit is spent, which turned the night red although the proxy had let
the request through. Run here with no cluster: the probe's own shell command, against a local proxy that
opens the tunnel and a server behind it that answers 403.
"""

from __future__ import annotations

import datetime
import os
import pathlib
import shutil
import socket
import ssl
import subprocess
import threading
from collections.abc import Iterator

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from tests.cluster import test_egress_proxy as proof

pytestmark = pytest.mark.skipif(shutil.which("curl") is None, reason="curl absent")

HOST = "api.github.com"


def _certificate(directory: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)])
    now = datetime.datetime.now(datetime.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_file, key_file = directory / "cert.pem", directory / "key.pem"
    cert_file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return cert_file, key_file


@pytest.fixture
def proxy(tmp_path: pathlib.Path) -> Iterator[tuple[str, pathlib.Path]]:
    """A proxy that accepts one CONNECT, and the rate-limited origin at the other end of the tunnel."""
    cert_file, key_file = _certificate(tmp_path)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_file, key_file)
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    server.settimeout(30)

    def serve() -> None:
        connection, _ = server.accept()
        with connection:
            connection.settimeout(30)
            while b"\r\n\r\n" not in connection.recv(65536):
                pass
            connection.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            with context.wrap_socket(connection, server_side=True) as tunnel:
                tunnel.recv(65536)
                tunnel.sendall(b"HTTP/1.1 403 rate limit exceeded\r\nContent-Length: 0\r\n\r\n")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.getsockname()[1]}", cert_file
    thread.join(timeout=30)
    server.close()


def test_an_origin_that_refuses_does_not_fail_the_proxy_s_proof(
    proxy: tuple[str, pathlib.Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    address, certificate = proxy

    def run_here(namespace: str, name: str, script: str) -> str:
        environment = {"PATH": os.environ["PATH"], "CURL_CA_BUNDLE": str(certificate)}
        done = subprocess.run(
            ["sh", "-c", script], capture_output=True, text=True, timeout=60, env=environment, check=True
        )
        return done.stdout

    monkeypatch.setattr(proof, "PROXY", address)
    monkeypatch.setattr(proof, "run_probe", run_here)
    proof.test_an_allowlisted_domain_passes()
