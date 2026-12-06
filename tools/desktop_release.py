#!/usr/bin/env python3
"""What `release.yml` asks of the desktop release (S89-50, ADR 0243 section 9).

    desktop_release.py preflight --platform macos-arm64 [--allow-unsigned]
    desktop_release.py sidecars  --platform ... --cli dist/cli --outpost dist/outpost --version X
    desktop_release.py config    --platform ... --version X --pubkey KEY --external-bin binaries/tranibor ...
    desktop_release.py stage     --platform ... --bundle <bundle dir> --version X --out dist/desktop
    desktop_release.py manifest  dist/desktop --version X [--notes TEXT]

Two kinds of key are never the same thing here:

- the operating systems' certificates (Developer ID with notarization, Authenticode): BLOCKERS S62-07.
  `preflight` refuses a build without them, naming each secret that is missing and never a value. A person who
  accepts the interim (files published unsigned, which Gatekeeper refuses and SmartScreen warns about) says so
  by setting the repository variable `DESKTOP_ALLOW_UNSIGNED=true`; the refusal becomes a warning that goes
  in the release notes;
- the updater's own Ed25519 key (`TAURI_SIGNING_PRIVATE_KEY`, public half in `DESKTOP_UPDATER_PUBKEY`): never
  waived, because an installed app trusts that key alone to decide what it installs.

The module reads files and the environment only; it runs before the workspace is installed.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import sys
from collections.abc import Mapping, Sequence
from typing import Any

PRODUCT = "Tranibor"
SIGN_WINDOWS = "tools/desktop_sign_windows.ps1"
#: The updater's key: its private half signs `latest.json` and every updater artifact, its public half is
#: compiled into the app (`plugins.updater.pubkey`).
UPDATER_SECRETS = ("TAURI_SIGNING_PRIVATE_KEY", "DESKTOP_UPDATER_PUBKEY")
#: The certificates, by operating system (the names BLOCKERS S62-07 gives, shared with the CLI binaries).
SYSTEM_SECRETS: dict[str, tuple[str, ...]] = {
    "macos": (
        "MACOS_CERTIFICATE_P12_BASE64",
        "MACOS_CERTIFICATE_PASSWORD",
        "MACOS_SIGNING_IDENTITY",
        "MACOS_NOTARY_APPLE_ID",
        "MACOS_NOTARY_TEAM_ID",
        "MACOS_NOTARY_PASSWORD",
    ),
    "windows": ("WINDOWS_CERTIFICATE_PFX_BASE64", "WINDOWS_CERTIFICATE_PASSWORD"),
    "linux": (),
}
UNSIGNED_CONSEQUENCE = {
    "macos": "Gatekeeper refuses the disk image a browser downloaded",
    "windows": "SmartScreen warns and a managed Windows blocks the installer",
}
#: platform -> (Rust target triple, updater platform key)
PLATFORMS: dict[str, tuple[str, str]] = {
    "macos-arm64": ("aarch64-apple-darwin", "darwin-aarch64"),
    "macos-x86_64": ("x86_64-apple-darwin", "darwin-x86_64"),
    "windows-x86_64": ("x86_64-pc-windows-msvc", "windows-x86_64"),
    "linux-x86_64": ("x86_64-unknown-linux-gnu", "linux-x86_64"),
}
#: The CLI's own file names (`tools/cli_binary/release.py`) and the runner's: none for Windows (ADR 0262 §10).
CLI_FILES = {
    "macos-arm64": "tranibor-macos-arm64",
    "macos-x86_64": "tranibor-macos-x86_64",
    "windows-x86_64": "tranibor-windows-x86_64.exe",
    "linux-x86_64": "tranibor-linux-x86_64",
}
OUTPOST_FILES = {
    "macos-arm64": "tranibor-outpost-macos-arm64",
    "macos-x86_64": "tranibor-outpost-macos-x86_64",
    "linux-x86_64": "tranibor-outpost-linux-x86_64",
}
#: The updater artifact of each platform and the installer a person downloads, under `target/release/bundle`.
BUNDLE_SOURCES: dict[str, list[tuple[str, str, bool]]] = {
    # (glob, staged suffix, has an updater signature)
    "macos": [("macos/*.app.tar.gz", ".app.tar.gz", True), ("dmg/*.dmg", ".dmg", False)],
    "windows": [("nsis/*-setup.exe", "-setup.exe", True)],
    "linux": [("appimage/*.AppImage", ".AppImage", True), ("deb/*.deb", ".deb", False)],
}
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z][0-9A-Za-z.-]{0,30})?")


class RefusedError(Exception):
    """The release must not go on; the message names what is wrong, never a secret's value."""


def _family(platform: str) -> str:
    if platform not in PLATFORMS:
        raise RefusedError(f"unknown platform {platform!r}")
    return platform.split("-", maxsplit=1)[0]


def _absent(names: Sequence[str], env: Mapping[str, str]) -> list[str]:
    # An absent secret reaches a step as an empty string.
    return [name for name in names if not env.get(name, "").strip()]


def preflight(platform: str, env: Mapping[str, str], *, allow_unsigned: bool) -> list[str]:
    """Warnings (what a waived certificate costs), or `RefusedError`. Reads whether a secret is set only."""
    family = _family(platform)
    no_updater_key = _absent(UPDATER_SECRETS, env)
    if no_updater_key:
        raise RefusedError(
            f"the updater's key is missing ({', '.join(no_updater_key)}): an installed app could not tell "
            "tell this build's updates from anyone's, and this is never waived"
        )
    no_certificate = _absent(SYSTEM_SECRETS[family], env)
    if not no_certificate:
        return []
    if not allow_unsigned:
        raise RefusedError(
            f"refusing to publish an unsigned {platform} build: missing {', '.join(no_certificate)} "
            "(BLOCKERS S62-07). Add them to the repository's secrets, or set the repository variable "
            "DESKTOP_ALLOW_UNSIGNED=true to publish unsigned files on purpose."
        )
    return [
        f"{platform} is published UNSIGNED on purpose (DESKTOP_ALLOW_UNSIGNED): missing "
        f"{', '.join(no_certificate)}; {UNSIGNED_CONSEQUENCE[family]}."
    ]


def sidecars(
    platform: str, cli: pathlib.Path, outpost: pathlib.Path, out: pathlib.Path, version: str
) -> list[str]:
    """Copy the release's `tranibor` (and `tranibor-outpost`) to `<out>/<name>-<triple>`: the names Tauri's
    `externalBin` asks for. Each directory's `manifest.json` must be this release's. Returns `externalBin`."""
    _family(platform)
    triple = PLATFORMS[platform][0]
    suffix = ".exe" if platform.startswith("windows") else ""
    wanted = [("tranibor", cli, CLI_FILES[platform])]
    if platform in OUTPOST_FILES:
        wanted.append(("tranibor-outpost", outpost, OUTPOST_FILES[platform]))
    out.mkdir(parents=True, exist_ok=True)
    external: list[str] = []
    for name, directory, file in wanted:
        manifest = directory / "manifest.json"
        found = json.loads(manifest.read_text("utf-8")).get("version") if manifest.is_file() else None
        if found != version:
            raise RefusedError(
                f"{directory} has release {found!r}, not {version}: the app ships its own release's binaries"
            )
        source = directory / file
        if not source.is_file():
            raise RefusedError(f"{source} is missing: {file} is built by the release's binary jobs")
        target = out / f"{name}-{triple}{suffix}"
        shutil.copyfile(source, target)
        target.chmod(0o755)
        external.append(f"binaries/{name}")
    return external


def build_config(
    platform: str, version: str, pubkey: str, external_bin: Sequence[str], *, sign_windows: bool = False
) -> dict[str, Any]:
    """The `--config` that `tauri build` merges over `tauri.conf.json`: the tag's version, the sidecars this
    platform has, and the updater's public key (public, so a repository variable and not a secret)."""
    _family(platform)
    if not VERSION.fullmatch(version):
        raise RefusedError(f"{version!r} is not a release version (x.y.z)")
    if not pubkey.strip():
        raise RefusedError("the updater's public key is empty: an app built without it updates to anything")
    config: dict[str, Any] = {
        "version": version,
        "bundle": {"externalBin": list(external_bin)},
        "plugins": {"updater": {"pubkey": pubkey.strip()}},
    }
    if sign_windows:
        # Tauri calls it for the app's executable and for the installer, `%1` being the file.
        config["bundle"]["windows"] = {
            "signCommand": {"cmd": "pwsh", "args": ["-NoProfile", "-File", SIGN_WINDOWS, "%1"]}
        }
    return config


def _one(root: pathlib.Path, pattern: str) -> pathlib.Path:
    found = sorted(root.glob(pattern))
    if len(found) != 1:
        raise RefusedError(f"expected one {pattern} under {root}, found {len(found)}")
    return found[0]


def stage(platform: str, bundle: pathlib.Path, version: str, out: pathlib.Path) -> list[pathlib.Path]:
    """Copy what `tauri build` made to `<out>/Tranibor-<version>-<platform><suffix>`. Each updater artifact
    needs its signature beside it, or the installer would be one nobody could update to."""
    family = _family(platform)
    out.mkdir(parents=True, exist_ok=True)
    written: list[pathlib.Path] = []
    for pattern, suffix, signed in BUNDLE_SOURCES[family]:
        source = _one(bundle, pattern)
        names = [(source, f"{PRODUCT}-{version}-{platform}{suffix}")]
        if signed:
            signature = source.with_name(source.name + ".sig")
            if not signature.is_file() or not signature.read_text("utf-8").strip():
                raise RefusedError(
                    f"{source.name} has no updater signature: TAURI_SIGNING_PRIVATE_KEY did not sign it"
                )
            names.append((signature, f"{PRODUCT}-{version}-{platform}{suffix}.sig"))
        for path, name in names:
            shutil.copyfile(path, out / name)
            written.append(out / name)
    return written


def _updater_name(platform: str, version: str) -> str:
    family = _family(platform)
    suffix = next(s for _, s, signed in BUNDLE_SOURCES[family] if signed)
    return f"{PRODUCT}-{version}-{platform}{suffix}"


def write_manifest(staged: pathlib.Path, version: str, repository: str, notes: str) -> dict[str, Any]:
    """`latest.json`, the static manifest Tauri's updater reads, for the four platforms or none: one that
    quietly lacked one would leave that system's people on a version nobody tells them to leave."""
    if not repository.startswith("https://"):
        raise RefusedError(f"the release address must be https, not {repository!r}")
    if not VERSION.fullmatch(version):
        raise RefusedError(f"{version!r} is not a release version (x.y.z)")
    platforms: dict[str, dict[str, str]] = {}
    for platform, (_, key) in PLATFORMS.items():
        name = _updater_name(platform, version)
        artifact, signature = staged / name, staged / f"{name}.sig"
        if not artifact.is_file() or not signature.is_file() or not signature.read_text("utf-8").strip():
            raise RefusedError(f"{platform}: {name} or its signature is missing; no manifest is written")
        platforms[key] = {
            "signature": signature.read_text("utf-8").strip(),
            "url": f"{repository.rstrip('/')}/releases/download/v{version}/{name}",
        }
    from datetime import UTC, datetime

    document = {
        "version": version,
        "notes": notes,
        "pub_date": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platforms": platforms,
    }
    (staged / "latest.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return document


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("preflight", "sidecars", "config", "stage"):
        command = commands.add_parser(name)
        command.add_argument("--platform", required=True, choices=sorted(PLATFORMS))
        if name == "preflight":
            command.add_argument("--allow-unsigned", action="store_true")
        else:
            command.add_argument("--version", required=True)
        if name == "sidecars":
            command.add_argument("--cli", type=pathlib.Path, required=True)
            command.add_argument("--outpost", type=pathlib.Path, required=True)
            command.add_argument("--out", type=pathlib.Path, required=True)
        if name == "config":
            command.add_argument("--pubkey", default=None, help="default: $DESKTOP_UPDATER_PUBKEY")
            command.add_argument("--external-bin", action="append", default=[])
            command.add_argument("--sign-windows", action="store_true")
        if name == "stage":
            command.add_argument("--bundle", type=pathlib.Path, required=True)
            command.add_argument("--out", type=pathlib.Path, required=True)
    manifest = commands.add_parser("manifest")
    manifest.add_argument("staged", type=pathlib.Path)
    manifest.add_argument("--version", required=True)
    manifest.add_argument(
        "--repository", required=True, help="the release repository's address; the workflow passes it"
    )
    manifest.add_argument("--notes", default="")
    args = parser.parse_args(argv)
    try:
        if args.command == "preflight":
            for line in preflight(args.platform, os.environ, allow_unsigned=args.allow_unsigned):
                print(f"::warning::{line}")
        elif args.command == "sidecars":
            print(json.dumps(sidecars(args.platform, args.cli, args.outpost, args.out, args.version)))
        elif args.command == "config":
            pubkey = args.pubkey if args.pubkey is not None else os.environ.get("DESKTOP_UPDATER_PUBKEY", "")
            print(
                json.dumps(
                    build_config(
                        args.platform, args.version, pubkey, args.external_bin, sign_windows=args.sign_windows
                    )
                )
            )
        elif args.command == "stage":
            for path in stage(args.platform, args.bundle, args.version, args.out):
                print(path)
        else:
            write_manifest(args.staged, args.version, args.repository, args.notes)
    except RefusedError as refusal:
        print(f"desktop release refused: {refusal}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
