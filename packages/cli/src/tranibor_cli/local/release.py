# SPDX-License-Identifier: Apache-2.0
"""`release.env`: the release `up` starts, and the digests of its images, read from a verified source.

The bundle names each image of this repository `<image>:${TRANIBOR_VERSION}@${TRANIBOR_<COMPONENT>_DIGEST}`
and declares the variables in `x-release-env`. `up` writes them, for the CLI's own version (ADR 0243 §2),
from one of two sources, and from no other:

1. the release manifest the CLI ships (`release-images.json`, made by the release workflow, inside the binary
   whose signature covers it): its version must be the CLI's, and every digest well formed;
2. `cosign verify` of each image at that version, against the release workflow's keyless identity: the digest
   is the one the verified signature names (`critical.image.docker-manifest-digest`), not a tag's.

A source that does not answer is a refusal, not a fallback to the tag: compose would pull whatever the
registry says today.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable, Mapping
from importlib import resources
from typing import Any

from tranibor_core.publishing import PUBLISHING, SIGNING_ISSUER

from . import bundle
from .engine import LocalError, run

VERSION_VARIABLE = "TRANIBOR_VERSION"
#: A published release's version: what an image tag can hold (no `+`), so not the `0.0.0+unknown` of a tree
#: that is not installed.
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z][0-9A-Za-z.-]{0,30})?")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
DIGEST_VARIABLE = re.compile(r"TRANIBOR_([A-Z0-9]+)_DIGEST")
MANIFEST = "release-images.json"

Runner = Callable[[list[str]], Any]


def shipped_manifest() -> dict[str, Any] | None:
    """The manifest the CLI ships, or None (a source tree has none: the release workflow writes it)."""
    node = resources.files("tranibor_cli.local").joinpath(MANIFEST)
    if not node.is_file():
        return None
    data = json.loads(node.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise LocalError(f"the release manifest {MANIFEST} is not an object")
    return data


def components() -> dict[str, str]:
    """The digest variable of each image component, from `x-release-env`: `{"api": "TRANIBOR_API_DIGEST"}`."""
    found: dict[str, str] = {}
    for name in bundle.release_names():
        if name == VERSION_VARIABLE:
            continue
        match = DIGEST_VARIABLE.fullmatch(name)
        if match is None:
            raise LocalError(f"the bundle's x-release-env names {name}, which this CLI cannot resolve")
        found[match.group(1).lower()] = name
    return found


def _from_manifest(manifest: Mapping[str, Any], version: str, needed: Mapping[str, str]) -> dict[str, str]:
    if manifest.get("version") != version:
        raise LocalError(
            f"the release manifest this CLI ships is for {manifest.get('version')!r}, not {version}: "
            "refusing to start another release's images"
        )
    images = manifest.get("images")
    digests: dict[str, str] = {}
    for component, variable in needed.items():
        value = images.get(component) if isinstance(images, dict) else None
        if not isinstance(value, str) or not DIGEST.fullmatch(value):
            raise LocalError(f"the release manifest has no valid digest for the {component} image")
        digests[variable] = value
    return digests


def _verify_with_cosign(version: str, needed: Mapping[str, str]) -> dict[str, str]:
    cosign = shutil.which("cosign")
    if cosign is None:
        raise LocalError(
            f"this CLI ships no release manifest for {version} and `cosign` is not installed: the digests of "
            "the images cannot be verified. Install the release's `tranibor` binary, or cosign "
            "(https://docs.sigstore.dev/cosign/)."
        )
    identity = PUBLISHING.signing_identity(f"refs/tags/v{version}")
    digests: dict[str, str] = {}
    for component, variable in needed.items():
        image = f"{PUBLISHING.image_name(component)}:{version}"
        done = run(
            [
                cosign, "verify", image,
                "--certificate-identity", identity,
                "--certificate-oidc-issuer", SIGNING_ISSUER,
                "--output", "json",
            ]
        )  # fmt: skip
        if done.returncode != 0:
            raise LocalError(
                f"cosign could not verify {image} as signed by the release workflow: refusing to start it"
            )
        digests[variable] = _digest_of(done.stdout, image)
    return digests


def _digest_of(output: str, image: str) -> str:
    try:
        entries = json.loads(output)
        found = {e["critical"]["image"]["docker-manifest-digest"] for e in entries}
    except (ValueError, KeyError, TypeError):
        raise LocalError(f"cosign's answer for {image} is not a signature payload") from None
    digest = str(next(iter(found))) if len(found) == 1 else ""
    if not DIGEST.fullmatch(digest):
        raise LocalError(f"cosign names no single digest for {image}")
    return digest


def resolve(version: str) -> dict[str, str]:
    """The content of `release.env` for `version`, in `x-release-env`'s order."""
    if not VERSION.fullmatch(version):
        raise LocalError(f"this CLI is {version!r}, which is no release: its images cannot be named")
    needed = components()
    manifest = shipped_manifest()
    digests = (
        _from_manifest(manifest, version, needed)
        if manifest is not None
        else _verify_with_cosign(version, needed)
    )
    values = {VERSION_VARIABLE: version, **digests}
    return {name: values[name] for name in bundle.release_names()}
