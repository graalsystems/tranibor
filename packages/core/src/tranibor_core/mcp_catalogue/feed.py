# SPDX-License-Identifier: Apache-2.0
"""The signed feed of the MCP catalogue (ADR 0263): build, sign, verify, and keep a bundle.

The project publishes the catalogue of `main` as a bundle, `mcp-catalogue.tar.gz`, beside a detached
Ed25519 signature. A deployment that opts in downloads both (the API, `services/mcp_catalogue_feed`),
and this module decides whether the bundle may be served:

- the signature verifies under the pinned public key (or the operator's, when they set one);
- the archive holds `catalogue.json` and, optionally, `icons/<id>.svg|png`, nothing else, every member a
  small regular file with a plain name;
- the catalogue honours **this code's** schema and `schema_version`: an entry's field this code does not
  know is dropped before validation (an additive field, an icon, cannot stop an older release from
  taking newer entries), while a field it knows must be valid and a different `schema_version` refuses
  the whole bundle (a field whose meaning changed bumps it);
- it is newer than the bundled file.

Any refusal raises `FeedError`, and the caller keeps serving what it served. Nothing here reads the
network; nothing here writes outside the cache directory it is given.
"""

from __future__ import annotations

import base64
import binascii
import gzip
import io
import json
import os
import re
import tarfile
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from tranibor_core.catalogues import CALVER, CatalogueError

from . import SCHEMA_PATH, McpCatalogue, McpEntry, bundled, catalogue_of

HERE = Path(__file__).parent
#: The project's public key, base64 of the 32 raw bytes. Its private half is a repository secret.
PINNED_PUBLIC_KEY = (HERE / "feed_public_key").read_text(encoding="utf-8").strip()
#: The directory of the kept bundle's icons, inside the cache directory.
ICONS_NAME = "icons"

BUNDLE_NAME = "mcp-catalogue.tar.gz"
SIGNATURE_NAME = f"{BUNDLE_NAME}.sig"
CATALOGUE_MEMBER = "catalogue.json"
#: A bundle larger than this is refused before it is opened.
MAX_BUNDLE_BYTES = 8 * 1024 * 1024
MAX_CATALOGUE_BYTES = 4 * 1024 * 1024
MAX_ICON_BYTES = 64 * 1024
ICON_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}\.(svg|png)$")
#: The file in the cache directory that says when the kept bundle was fetched.
FETCHED_AT_NAME = "fetched_at"


class FeedError(CatalogueError):
    """A bundle that may not be served, and why."""


@dataclass(frozen=True)
class Bundle:
    """A verified bundle: its catalogue as a dict and its icons, by file name."""

    raw: dict[str, Any]
    icons: dict[str, bytes] = field(default_factory=dict)


# ------------------------------------------------------------------------------ building


def _member(name: str, data: bytes) -> tuple[tarfile.TarInfo, bytes]:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mtime = 0
    info.mode = 0o644
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    return info, data


def build_bundle(raw: dict[str, Any], icons: dict[str, bytes] | None = None) -> bytes:
    """The bundle of a validated catalogue: byte-deterministic for the same input."""
    members = [_member(CATALOGUE_MEMBER, catalogue_json(raw))]
    for name in sorted(icons or {}):
        if not ICON_NAME.match(name):
            raise FeedError(f"icon {name!r}: a file name such as `github.svg` or `notion.png`")
        members.append(_member(f"icons/{name}", (icons or {})[name]))
    tar_bytes = io.BytesIO()
    with tarfile.open(fileobj=tar_bytes, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for info, data in members:
            archive.addfile(info, io.BytesIO(data))
    out = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=out, mtime=0) as zipped:
        zipped.write(tar_bytes.getvalue())
    return out.getvalue()


def catalogue_json(raw: dict[str, Any]) -> bytes:
    """The catalogue as the bundle carries it: JSON, keys in the file's order, dates as text."""
    return (json.dumps(raw, ensure_ascii=False, indent=1, default=str) + "\n").encode("utf-8")


def sign(bundle: bytes, private_pem: bytes) -> bytes:
    """The detached signature of a bundle: base64 of the Ed25519 signature, one line."""
    key = load_pem_private_key(private_pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise FeedError("the signing key is not an Ed25519 private key (PEM, PKCS#8)")
    return base64.b64encode(key.sign(bundle)) + b"\n"


def public_key_of(private_pem: bytes) -> str:
    """The base64 public key of an Ed25519 private key, as `feed_public_key` holds it."""
    key = load_pem_private_key(private_pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise FeedError("the signing key is not an Ed25519 private key (PEM, PKCS#8)")
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    return base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()


# ------------------------------------------------------------------------------ verifying


def verify_signature(bundle: bytes, signature: bytes, public_key: str | None = None) -> None:
    """Raises `FeedError` unless `signature` is the signature of `bundle` under the key."""
    try:
        key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(public_key or PINNED_PUBLIC_KEY, validate=True)
        )
    except (binascii.Error, ValueError) as bad:
        raise FeedError("the feed's public key is not 32 bytes of base64") from bad
    try:
        key.verify(base64.b64decode(signature.strip(), validate=True), bundle)
    except (binascii.Error, ValueError, InvalidSignature) as bad:
        raise FeedError("the bundle's signature does not verify under the feed's public key") from bad


def _members(bundle: bytes) -> dict[str, bytes]:
    if len(bundle) > MAX_BUNDLE_BYTES:
        raise FeedError(f"the bundle is larger than {MAX_BUNDLE_BYTES} bytes")
    found: dict[str, bytes] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:gz") as archive:
            for info in archive.getmembers():
                if info.isdir() and info.name in ("icons", "icons/"):
                    continue
                if not info.isfile():
                    raise FeedError(f"{info.name!r} is not a regular file")
                name = info.name
                limit = MAX_CATALOGUE_BYTES if name == CATALOGUE_MEMBER else MAX_ICON_BYTES
                plain_icon = name.startswith("icons/") and ICON_NAME.match(name.removeprefix("icons/"))
                if name != CATALOGUE_MEMBER and not plain_icon:
                    raise FeedError(f"{name!r} has no place in a catalogue bundle")
                if info.size > limit or name in found:
                    raise FeedError(f"{name!r} is too large or appears twice")
                handle = archive.extractfile(info)
                assert handle is not None  # a regular file
                found[name] = handle.read(limit + 1)
    except (tarfile.TarError, EOFError, OSError, gzip.BadGzipFile) as bad:
        raise FeedError(f"the bundle is not a readable tar.gz: {bad}") from bad
    if CATALOGUE_MEMBER not in found:
        raise FeedError(f"the bundle holds no {CATALOGUE_MEMBER}")
    return found


def _known_fields_only(raw: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """The catalogue without the entry fields this code's schema does not name (additive ones)."""
    known = set(schema["$defs"]["entry"]["properties"])
    entries = raw.get("entries")
    if not isinstance(entries, list):
        return raw
    kept = [{k: v for k, v in e.items() if k in known} if isinstance(e, dict) else e for e in entries]
    return {**raw, "entries": kept}


def validate(found: Any) -> dict[str, Any]:
    """The catalogue of a bundle, checked against this code's schema; `FeedError` says what is wrong."""
    if not isinstance(found, dict):
        raise FeedError(f"{CATALOGUE_MEMBER}: the top level must be an object")
    raw: dict[str, Any] = found
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    understood = schema["properties"]["schema_version"]["const"]
    if raw.get("schema_version") != understood:
        raise FeedError(
            f"schema_version {raw.get('schema_version')!r}: this release reads {understood}; "
            "upgrade to take it"
        )
    raw = _known_fields_only(raw, schema)
    errors = sorted(Draft202012Validator(schema).iter_errors(raw), key=lambda e: list(e.absolute_path))
    if errors:
        first = errors[0]
        where = "/".join(str(p) for p in first.absolute_path) or "<root>"
        raise FeedError(
            f"{CATALOGUE_MEMBER} does not honour the schema ({len(errors)}): {where}: {first.message}"
        )
    if not CALVER.match(str(raw["catalogue_version"])):
        raise FeedError(f"catalogue_version {raw['catalogue_version']!r} is not a CalVer")
    ids = [e["id"] for e in raw["entries"]]
    if len(ids) != len(set(ids)):
        raise FeedError(f"{CATALOGUE_MEMBER}: duplicate ids")
    for entry in raw["entries"]:  # what the schema cannot say: a template's settings fill it (#953)
        try:
            McpEntry.model_validate(entry)
        except ValidationError as invalid:
            reason = invalid.errors()[0]["msg"]
            raise FeedError(f"{CATALOGUE_MEMBER}: entry {entry['id']}: {reason}") from invalid
    return raw


def open_bundle(bundle: bytes, signature: bytes, public_key: str | None = None) -> Bundle:
    """A bundle whose signature verifies, whose members are what a bundle holds, and whose catalogue
    honours this code's schema. The signature is checked before anything is decompressed."""
    verify_signature(bundle, signature, public_key)
    members = _members(bundle)
    try:
        raw = json.loads(members.pop(CATALOGUE_MEMBER).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as bad:
        raise FeedError(f"{CATALOGUE_MEMBER} is not JSON: {bad}") from bad
    icons = {name.removeprefix("icons/"): data for name, data in members.items()}
    return Bundle(raw=validate(raw), icons=icons)


def _calver(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def is_newer(raw: dict[str, Any], than: McpCatalogue | None = None) -> bool:
    """Whether the bundle's catalogue is newer than the bundled file: a later CalVer, or the same one
    generated later. After an upgrade the image's file may be the newer one, and it wins."""
    base = (than or bundled()).meta
    generated = datetime.fromisoformat(str(raw["generated_at"]).replace("Z", "+00:00"))
    return (_calver(str(raw["catalogue_version"])), generated) > (
        _calver(base.catalogue_version),
        base.generated_at,
    )


# ------------------------------------------------------------------------------ keeping


def _write_atomically(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def take(
    bundle: bytes,
    signature: bytes,
    cache_dir: Path,
    *,
    public_key: str | None = None,
    fetched_at: datetime | None = None,
) -> McpCatalogue:
    """Verifies a downloaded bundle and keeps it in `cache_dir`, then answers its catalogue.

    `FeedError` when it may not be served (the cache is left as it was). The caller hands the result
    to `use_feed`. The bundle is kept whole, signature beside it, and verified again when read back.
    """
    opened = open_bundle(bundle, signature, public_key)
    if not is_newer(opened.raw):
        raise FeedError(
            f"the feed's catalogue {opened.raw['catalogue_version']} is not newer than the bundled "
            f"{bundled().meta.catalogue_version}"
        )
    when = (fetched_at or datetime.now(UTC)).astimezone(UTC)
    cache_dir.mkdir(parents=True, exist_ok=True)
    _write_atomically(cache_dir / BUNDLE_NAME, bundle)
    _write_atomically(cache_dir / SIGNATURE_NAME, signature)
    _write_atomically(cache_dir / FETCHED_AT_NAME, when.isoformat().encode())
    _keep_icons(cache_dir, opened.icons)
    return catalogue_of(opened.raw, origin="feed", fetched_at=when)


def _keep_icons(cache_dir: Path, icons: dict[str, bytes]) -> None:
    """The bundle's icons as files of `cache_dir/icons`, replacing the previous set whole."""
    target = cache_dir / ICONS_NAME
    target.mkdir(exist_ok=True)
    for name, data in icons.items():  # the names were checked by `_members`
        _write_atomically(target / name, data)
    for stale in target.iterdir():
        if stale.name not in icons:
            stale.unlink(missing_ok=True)


def icons_of(cache_dir: Path) -> Path:
    """Where the served feed's icons are: hand it to `use_feed` with the catalogue."""
    return cache_dir / ICONS_NAME


def kept(cache_dir: Path, *, public_key: str | None = None) -> McpCatalogue | None:
    """The catalogue of the bundle kept in `cache_dir`, verified again, if it is still newer than the
    bundled file; `None` when there is none. `FeedError` when what is kept may not be served."""
    bundle_path, signature_path = cache_dir / BUNDLE_NAME, cache_dir / SIGNATURE_NAME
    if not bundle_path.is_file() or not signature_path.is_file():
        return None
    opened = open_bundle(bundle_path.read_bytes(), signature_path.read_bytes(), public_key)
    if not is_newer(opened.raw):
        return None
    _keep_icons(cache_dir, opened.icons)
    try:
        when = datetime.fromisoformat((cache_dir / FETCHED_AT_NAME).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        when = datetime.fromtimestamp(bundle_path.stat().st_mtime, UTC)
    return catalogue_of(opened.raw, origin="feed", fetched_at=when)


__all__ = [
    "BUNDLE_NAME",
    "PINNED_PUBLIC_KEY",
    "SIGNATURE_NAME",
    "Bundle",
    "FeedError",
    "build_bundle",
    "icons_of",
    "is_newer",
    "kept",
    "open_bundle",
    "public_key_of",
    "sign",
    "take",
    "validate",
    "verify_signature",
]
