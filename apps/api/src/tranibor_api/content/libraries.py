# SPDX-License-Identifier: Apache-2.0
"""The scripts a page may load from `/libs/` (ADR 0301 point 7): a closed list, read once at start-up.

`libs/manifest.json` names each file: `{"libraries": [{"name", "version", "file", "sha256", "licence"}]}`.
A request never reaches the disk: what it names is looked up in the map built here, so a path that climbs,
a directory or a file nobody listed is an unknown name like any other. A manifest that does not hold (a
field missing, bytes that are not the digest's) stops the API: a library is served as reviewed or not at all.

Adding one is a pull request: the file beside the manifest, its entry, its licence in
`THIRD_PARTY_NOTICES.md`. The list is empty until pages run (S95-15 vendors Mermaid and the chart library).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

LIBRARIES = Path(__file__).with_name("libs")
MANIFEST = "manifest.json"
MEDIA_TYPE = "text/javascript; charset=utf-8"
_FIELDS = frozenset({"name", "version", "file", "sha256", "licence"})
_FILE = re.compile(r"[a-z0-9][a-z0-9._-]*\.m?js")


class LibraryError(RuntimeError):
    """The manifest of the page libraries does not hold."""


@dataclass(frozen=True, slots=True)
class Library:
    name: str
    version: str
    file: str
    sha256: str
    licence: str
    content: bytes


def _library(directory: Path, entry: object) -> Library:
    if not isinstance(entry, dict) or set(entry) != _FIELDS:
        raise LibraryError(f"{MANIFEST}: an entry holds exactly {', '.join(sorted(_FIELDS))}: {entry!r}")
    if not all(isinstance(value, str) and value.strip() for value in entry.values()):
        raise LibraryError(f"{MANIFEST}: every field of an entry is a text with something in it: {entry!r}")
    file = entry["file"]
    if not _FILE.fullmatch(file):
        raise LibraryError(f"{MANIFEST}: `{file}` is not a script's file name (no directory, .js or .mjs)")
    if entry["version"] not in file:
        raise LibraryError(
            f"{MANIFEST}: `{file}` does not hold its version ({entry['version']}): browsers keep it for a "
            "year, so other bytes need another name"
        )
    path = directory / file
    if path.is_symlink() or not path.is_file():
        raise LibraryError(f"{MANIFEST}: `{file}` is not a file beside the manifest")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != entry["sha256"]:
        raise LibraryError(f"{MANIFEST}: the bytes of `{file}` are not those of its sha256")
    return Library(content=content, **entry)


def load(directory: Path = LIBRARIES) -> Mapping[str, Library]:
    """The libraries by the name of their file. Raises `LibraryError` when the manifest does not hold."""
    try:
        manifest = json.loads((directory / MANIFEST).read_text("utf-8"))
    except (OSError, ValueError) as error:
        raise LibraryError(f"{MANIFEST}: {error}") from error
    entries = manifest.get("libraries") if isinstance(manifest, dict) else None
    if not isinstance(entries, list):
        raise LibraryError(f"{MANIFEST}: `libraries` is a list")
    found: dict[str, Library] = {}
    for entry in entries:
        library = _library(directory, entry)
        if library.file in found:
            raise LibraryError(f"{MANIFEST}: `{library.file}` is listed twice")
        found[library.file] = library
    return MappingProxyType(found)
