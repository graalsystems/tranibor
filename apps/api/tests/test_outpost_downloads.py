# SPDX-License-Identifier: Apache-2.0
"""S89-26b: the instance serves `tranibor-outpost` under `/downloads/outpost/`, and `tranibor local up`
accepts it.

`tranibor local up` (S89-29, ADR 0243 §3) fetches `<instance>/downloads/outpost/manifest.json`, picks
the line of
its own OS and processor, downloads the file and checks its size and sha256 before it makes it
executable. Here a
temporary `TRANIBOR_OUTPOST_DIR` holds fake binaries and the manifest `tools/cli_binary/release.py`
writes, a real
HTTP server serves them, and the client's own rules (mirrored below, and the real client when it is in
the tree)
read what comes back.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import socket
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import AsyncClient

VERSION = "9.9.9"
PLATFORMS = {
    ("linux", "x86_64"): "tranibor-outpost-linux-x86_64",
    ("linux", "arm64"): "tranibor-outpost-linux-arm64",
    ("macos", "arm64"): "tranibor-outpost-macos-arm64",
    ("macos", "x86_64"): "tranibor-outpost-macos-x86_64",
}
ROOT = Path(__file__).resolve().parents[3]


def _release_module() -> Any:
    spec = importlib.util.spec_from_file_location("cli_binary_release", ROOT / "tools/cli_binary/release.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def make_bundle(directory: Path, *, version: str = VERSION, tamper: str | None = None) -> dict[str, Any]:
    """Four fake binaries and the `manifest.json` and `SHA256SUMS` the release script writes for them."""
    directory.mkdir(parents=True, exist_ok=True)
    for name in PLATFORMS.values():
        (directory / name).write_bytes(f'#!/bin/sh\necho "tranibor-outpost {version} ({name})"\n'.encode())
    document = _release_module().write(directory, version, kind="outpost")
    if tamper is not None:
        original = (directory / tamper).read_bytes()
        (directory / tamper).write_bytes(original.replace(b"9.9.9", b"6.6.6"))
    return document  # type: ignore[no-any-return]


@pytest.fixture
def bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    from tranibor_api.config import reset_settings_cache

    directory = tmp_path / "outpost"
    manifest = make_bundle(directory)
    monkeypatch.setenv("TRANIBOR_OUTPOST_DIR", str(directory))
    monkeypatch.setenv("TRANIBOR_CLI_DIR", str(tmp_path / "no-cli"))
    reset_settings_cache()
    yield {"dir": directory, "manifest": manifest}
    reset_settings_cache()


# ─── the routes ───


async def test_the_manifest_is_served_as_written_without_any_sign_in(
    client: AsyncClient, bundle: dict[str, Any]
) -> None:
    response = await client.get("/downloads/outpost/manifest.json")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/json"
    raw = (bundle["dir"] / "manifest.json").read_bytes()
    assert response.content == raw
    assert response.json() == bundle["manifest"]
    assert {f["name"] for f in response.json()["files"]} == set(PLATFORMS.values())
    again = await client.get(
        "/downloads/outpost/manifest.json", headers={"If-None-Match": response.headers["etag"]}
    )
    assert again.status_code == 304


async def test_a_binary_carries_its_length_checksum_and_strong_etag(
    client: AsyncClient, bundle: dict[str, Any]
) -> None:
    entry = bundle["manifest"]["files"][0]
    response = await client.get(f"/downloads/outpost/{entry['name']}")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/octet-stream"
    assert response.headers["content-length"] == str(entry["size"])
    assert response.headers["etag"] == f'"sha256-{entry["sha256"]}"'
    assert response.headers["x-checksum-sha256"] == entry["sha256"]
    assert hashlib.sha256(response.content).hexdigest() == entry["sha256"]
    cached = await client.get(
        f"/downloads/outpost/{entry['name']}", headers={"If-None-Match": response.headers["etag"]}
    )
    assert cached.status_code == 304


async def test_the_checksums_file_is_served(client: AsyncClient, bundle: dict[str, Any]) -> None:
    response = await client.get("/downloads/outpost/SHA256SUMS")
    assert response.status_code == 200
    assert response.text == (bundle["dir"] / "SHA256SUMS").read_text()


@pytest.mark.parametrize(
    "name",
    [
        "unlisted.txt",
        "../manifest.json",
        "..%2Fmanifest.json",
        "tranibor-linux-x86_64",
        "tranibor-outpost-windows-x86_64.exe",
    ],
)
async def test_only_a_name_the_manifest_lists_is_served(
    client: AsyncClient, bundle: dict[str, Any], name: str
) -> None:
    (bundle["dir"] / "unlisted.txt").write_text("not in the manifest")
    assert (await client.get(f"/downloads/outpost/{name}")).status_code == 404


async def test_the_cli_and_the_outpost_do_not_serve_each_others_files(
    client: AsyncClient, bundle: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_CLI_DIR", str(tmp_path / "cli"))
    reset_settings_cache()
    (tmp_path / "cli").mkdir()
    (tmp_path / "cli" / "tranibor-linux-x86_64").write_bytes(b"cli")
    (tmp_path / "cli" / "manifest.json").write_text(
        json.dumps(
            {
                "version": VERSION,
                "files": [
                    {
                        "name": "tranibor-linux-x86_64",
                        "os": "linux",
                        "arch": "x86_64",
                        "sha256": hashlib.sha256(b"cli").hexdigest(),
                        "size": 3,
                    }
                ],
            }
        )
    )
    assert (await client.get("/downloads/cli/tranibor-outpost-linux-x86_64")).status_code == 404
    assert (await client.get("/downloads/outpost/tranibor-linux-x86_64")).status_code == 404


async def test_without_a_bundle_the_answer_is_a_clear_404_naming_the_release(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_OUTPOST_DIR", str(tmp_path / "nothing"))
    reset_settings_cache()
    for path in ("/downloads/outpost/manifest.json", "/downloads/outpost/tranibor-outpost-linux-x86_64"):
        response = await client.get(path)
        assert response.status_code == 404
        body = response.json()
        assert body["code"] == "no_outpost_bundled"
        assert "/releases/tag/v" in body["release_url"]
    reset_settings_cache()


@pytest.mark.parametrize(
    "mutate",
    [
        lambda m: m.update(files="nope"),
        lambda m: m["files"].append(dict(m["files"][0])),
        # a Windows line, or a line that is not an outpost file: never served as the runner
        lambda m: m["files"].append(
            {
                "name": "tranibor-outpost-windows-x86_64.exe",
                "os": "windows",
                "arch": "x86_64",
                "sha256": "0" * 64,
                "size": 1,
            }
        ),
        lambda m: m["files"][0].update(name="tranibor-linux-x86_64"),
    ],
)
async def test_a_manifest_that_does_not_hold_is_refused_not_served(
    client: AsyncClient, bundle: dict[str, Any], mutate: Any
) -> None:
    document = json.loads((bundle["dir"] / "manifest.json").read_text())
    mutate(document)
    (bundle["dir"] / "manifest.json").write_text(json.dumps(document))
    response = await client.get("/downloads/outpost/manifest.json")
    assert response.status_code == 503
    assert response.json()["code"] == "outpost_bundle_unusable"


async def test_a_file_whose_size_is_not_the_manifests_is_not_served(
    client: AsyncClient, bundle: dict[str, Any]
) -> None:
    name = PLATFORMS[("linux", "x86_64")]
    (bundle["dir"] / name).write_bytes(b"short")
    assert (await client.get(f"/downloads/outpost/{name}")).status_code == 503


async def test_a_listed_file_that_is_missing_is_refused_not_a_server_error(
    client: AsyncClient, bundle: dict[str, Any]
) -> None:
    name = PLATFORMS[("linux", "x86_64")]
    (bundle["dir"] / name).unlink()
    response = await client.get(f"/downloads/outpost/{name}")
    assert response.status_code == 503
    assert response.json()["code"] == "outpost_bundle_unusable"


async def test_the_routes_are_outside_the_contract_and_not_under_the_api_prefix(
    app: Any, client: AsyncClient
) -> None:
    import tranibor_contracts as contracts

    assert (await client.get("/api/v1/downloads/outpost/manifest.json")).status_code == 404
    assert not any(p.startswith("/downloads") for p in contracts.load_openapi()["paths"])
    assert not any(p.startswith("/downloads") for p in app.openapi()["paths"])


# ─── what `tranibor local up` accepts ───


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def live_instance(bundle: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """A real HTTP server on a local port with the download routes, over the fake bundle."""
    import uvicorn
    from fastapi import FastAPI
    from tranibor_api.errors import install_error_handlers
    from tranibor_api.routers import outpost_downloads

    port = _free_port()
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(outpost_downloads.router)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "the test server did not start"
        time.sleep(0.02)
    yield {"url": f"http://127.0.0.1:{port}", **bundle}
    server.should_exit = True
    thread.join(timeout=5)


# The rules of `tranibor_cli.local.runner` (S89-29), word for word where they decide: `fetch_manifest` takes a
# 200, a body under 64 KiB, a document with `version` equal to the CLI's and a `files` list; `entry_for`
# takes one
# line for the OS and processor, with a `name` of one path segment, a 64-hex `sha256` and a positive
# integer `size`;
# `install` takes the bytes only when their size and digest are the line's.
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _client_takes(base: str, version: str, system: str, arch: str) -> bytes:
    with httpx.Client(base_url=base, trust_env=False, follow_redirects=False) as http:
        answer = http.get("/downloads/outpost/manifest.json")
        assert answer.status_code == 200, "the stack serves no runner manifest"
        assert len(answer.content) <= 64 * 1024
        document = answer.json()
        assert document["version"] == version
        found = [f for f in document["files"] if f.get("os") == system and f.get("arch") == arch]
        assert len(found) == 1
        name, digest, size = found[0]["name"], found[0]["sha256"], found[0]["size"]
        assert _NAME.fullmatch(name) and _SHA256.fullmatch(digest)
        assert isinstance(size, int) and not isinstance(size, bool) and 0 < size <= 512 * 1024 * 1024
        body = http.get(f"/downloads/outpost/{name}")
        assert body.status_code == 200
        assert len(body.content) == size
        assert hashlib.sha256(body.content).hexdigest() == digest
        return body.content


@pytest.mark.parametrize("target", sorted(PLATFORMS))
def test_the_route_serves_what_the_client_accepts_for_every_platform(
    live_instance: dict[str, Any], target: tuple[str, str]
) -> None:
    content = _client_takes(live_instance["url"], VERSION, *target)
    assert content == (live_instance["dir"] / PLATFORMS[target]).read_bytes()


def test_the_client_has_no_runner_for_windows_in_the_manifest(live_instance: dict[str, Any]) -> None:
    document = httpx.get(f"{live_instance['url']}/downloads/outpost/manifest.json").json()
    assert not [f for f in document["files"] if f["os"] == "windows"]


def test_the_real_client_accepts_it(live_instance: dict[str, Any], tmp_path: Path) -> None:
    """`tranibor_cli.local.runner` itself (S89-29), when this tree has it: its `fetch_manifest`, `entry_for`
    and `_download` against the live server, then its own size and digest check."""
    runner = pytest.importorskip("tranibor_cli.local.runner")
    url = live_instance["url"]
    for target in sorted(PLATFORMS):
        entry = runner.entry_for(runner.fetch_manifest(url, VERSION), *target)
        assert entry.name == PLATFORMS[target]
        staged = tmp_path / f"{entry.name}.part"
        runner._download(url, entry, staged)
        assert staged.stat().st_size == entry.size and runner._digest(staged) == entry.sha256
    with pytest.raises(runner.LocalError):
        runner.fetch_manifest(url, "1.2.3")
