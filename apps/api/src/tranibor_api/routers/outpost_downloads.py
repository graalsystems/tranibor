# SPDX-License-Identifier: Apache-2.0
"""The person's runner `tranibor-outpost`, served by the instance (S89-26b, ADR 0262, ADR 0243 section 3).

`tranibor local up` (S89-29) downloads the runner from the stack it brings up, as `tranibor self update`
downloads the CLI: no GitHub on the way, the exact version of the instance. The four native files
(`tranibor-outpost-<linux|macos>-<x86_64|arm64>`, never Windows: ADR 0262 section 10) lie in
`TRANIBOR_OUTPOST_DIR` (`/opt/tranibor/outpost` in the API image) with `SHA256SUMS` and `manifest.json`,
written by `tools/cli_binary/release.py --kind outpost`; the manifest has the CLI's shape
(`routers/cli_downloads.py`).

- `GET /downloads/outpost/manifest.json`: the manifest as the build wrote it, once checked.
- `GET /downloads/outpost/<name>`: a file the manifest lists, or `SHA256SUMS`. Nothing else: the name is
  looked up
  in the manifest, never joined to a path.

Public and outside the OpenAPI contract, for the reasons of the CLI's routes, and under the same download rate
limit (`/downloads/` is its prefix). The client checks the size and the sha256 of what it fetches against the
manifest, so a manifest that lists anything but an outpost file is refused here rather than served.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import FileResponse

from ..config import get_settings
from ..errors import ApiError
from .cli_downloads import MANIFEST, SUMS, CliManifest, _broken, _etag, _not_modified, read_manifest

router = APIRouter(tags=["session"])

WHAT = "outpost"
#: Where the API image keeps the runner's binaries.
OUTPOST_DIR = Path("/opt/tranibor/outpost")
#: A file of this bundle: the runner's, for Linux or macOS.
_PREFIX = "tranibor-outpost-"


def outpost_dir() -> Path:
    return Path(get_settings().outpost_dir)


def read_outpost_manifest(directory: Path) -> tuple[CliManifest, bytes]:
    """The checked manifest and its bytes: the CLI's checks, and only the runner's files, never for
    Windows."""
    manifest, raw = read_manifest(directory, WHAT)
    for entry in manifest.files:
        if not entry.name.startswith(_PREFIX) or entry.os == "windows":
            raise _broken(
                f"the bundled {MANIFEST} lists `{entry.name}`, which is not a runner for Linux or macOS", WHAT
            )
    return manifest, raw


@router.get("/downloads/outpost/manifest.json", include_in_schema=False)
async def outpost_manifest(request: Request) -> Response:
    """The manifest of the bundled runner, as the build wrote it (its own bytes, its own checksums)."""
    _, raw = read_outpost_manifest(outpost_dir())
    etag = _etag(hashlib.sha256(raw).hexdigest())
    headers = {"ETag": etag, "Cache-Control": "no-cache"}
    if _not_modified(request, etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    return Response(content=raw, media_type="application/json", headers=headers)


@router.get("/downloads/outpost/{name}", include_in_schema=False)
async def outpost_file(name: str, request: Request) -> Response:
    """One file of the bundle: a runner the manifest lists, or `SHA256SUMS` (strong ETag, `Range`
    honoured)."""
    directory = outpost_dir()
    manifest, _ = read_outpost_manifest(directory)
    if name == SUMS:
        sums = directory / SUMS
        if not sums.is_file():
            raise ApiError(status.HTTP_404_NOT_FOUND, "Not found", f"this bundle has no {SUMS}")
        return FileResponse(
            sums, media_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-cache"}
        )
    entry = next((candidate for candidate in manifest.files if candidate.name == name), None)
    if entry is None:
        listed = ", ".join(candidate.name for candidate in manifest.files) or "none"
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "Not found",
            f"`{name}` is not a file of the bundled runner (it holds: {listed})",
        )
    path = directory / entry.name
    if not path.is_file():
        raise _broken(f"`{entry.name}` is in the manifest but not in the bundle", WHAT)
    if path.stat().st_size != entry.size:
        raise _broken(f"`{entry.name}` does not have the size its manifest gives", WHAT)
    etag = _etag(entry.sha256)
    headers = {"ETag": etag, "Cache-Control": "no-cache", "X-Checksum-Sha256": entry.sha256}
    if _not_modified(request, etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    return FileResponse(path, media_type="application/octet-stream", filename=entry.name, headers=headers)
