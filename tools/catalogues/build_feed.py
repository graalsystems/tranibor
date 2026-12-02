#!/usr/bin/env python3
"""Builds, signs and verifies the MCP catalogue's feed bundle (ADR 0263).

    uv run python -m tools.catalogues.build_feed build --out dist/feed        # the bundle, deterministic
    CATALOGUE_FEED_SIGNING_KEY="$(cat key.pem)" \\
      uv run python -m tools.catalogues.build_feed sign dist/feed/mcp-catalogue.tar.gz
    uv run python -m tools.catalogues.build_feed verify dist/feed/mcp-catalogue.tar.gz

`build` reads the shipped `catalogue.yaml` (validated like the API validates it) and the icons beside it,
when there are any, and writes `mcp-catalogue.tar.gz`: the same input gives the same bytes. `sign` reads
the Ed25519 private key (PEM, PKCS#8) from an environment variable, refuses a key whose public half is
not the one pinned in `tranibor_core/mcp_catalogue/feed_public_key`, and writes the `.sig` beside the
bundle. `verify` opens the bundle exactly as a deployment does. Nothing here reads the network.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from tranibor_core.catalogues import read_catalogue
from tranibor_core.mcp_catalogue import CATALOGUE_PATH, ICONS_DIR, SCHEMA_PATH, feed

KEY_ENV = "CATALOGUE_FEED_SIGNING_KEY"


def icons(raw: dict[str, object], directory: Path = ICONS_DIR) -> dict[str, bytes]:
    """The icon files the catalogue's entries name (`icon: <file>`), when the directory exists."""
    if not directory.is_dir():
        return {}
    named = {
        str(entry["icon"])
        for entry in raw["entries"]  # type: ignore[attr-defined]
        if isinstance(entry, dict) and entry.get("icon")
    }
    found = {path.name: path.read_bytes() for path in sorted(directory.iterdir()) if path.is_file()}
    missing = sorted(named - set(found))
    if missing:
        raise feed.FeedError(f"entries name icons that are not in {directory}: {', '.join(missing)}")
    return {name: data for name, data in found.items() if name in named}


def build(out: Path) -> Path:
    raw = read_catalogue(CATALOGUE_PATH, SCHEMA_PATH)
    bundle = feed.build_bundle(raw, icons(raw))
    out.mkdir(parents=True, exist_ok=True)
    target = out / feed.BUNDLE_NAME
    target.write_bytes(bundle)
    return target


def sign(bundle_path: Path, key_env: str = KEY_ENV) -> Path:
    private = os.environ.get(key_env, "").encode()
    if not private.strip():
        raise feed.FeedError(f"{key_env} is empty: no key to sign with")
    if feed.public_key_of(private) != feed.PINNED_PUBLIC_KEY:
        raise feed.FeedError(
            f"the key in {key_env} is not the one pinned in feed_public_key: "
            "deployments would refuse the bundle"
        )
    target = bundle_path.with_name(bundle_path.name + ".sig")
    target.write_bytes(feed.sign(bundle_path.read_bytes(), private))
    return target


def verify(bundle_path: Path, public_key: str | None = None) -> str:
    signature = bundle_path.with_name(bundle_path.name + ".sig").read_bytes()
    opened = feed.open_bundle(bundle_path.read_bytes(), signature, public_key)
    return (
        f"{opened.raw['catalogue_version']}: {len(opened.raw['entries'])} entries, {len(opened.icons)} icons"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    building = commands.add_parser("build", help="write the bundle")
    building.add_argument("--out", type=Path, default=Path("dist/catalogue-feed"))
    signing = commands.add_parser("sign", help="write the bundle's signature")
    signing.add_argument("bundle", type=Path)
    signing.add_argument("--key-env", default=KEY_ENV)
    verifying = commands.add_parser("verify", help="open the bundle as a deployment does")
    verifying.add_argument("bundle", type=Path)
    verifying.add_argument("--public-key", default=None)
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            print(build(args.out))
        elif args.command == "sign":
            print(sign(args.bundle, args.key_env))
        else:
            print(verify(args.bundle, args.public_key))
    except feed.FeedError as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
