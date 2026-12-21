# SPDX-License-Identifier: Apache-2.0
"""The organisation's title font, carried to a page (S102-15, ADR 0309 §4).

A theme may name a title font (`fonts.title`: a family, a weight, and up to eight faces, each a woff2 file the
API serves under `/api/v1/`, public because the sign-in page is drawn with it). The console loads those files
from its own origin. A page cannot: its policy names one place for fonts, the content host's `/libs/`, and its
origin is opaque. So the content host serves the faces itself, and only those:

- a face is read through this API's own routes (`read`), as the console's browser reads it: a GET of the path
  the theme names, with no cookie and no token, so it reaches only what is public already. The path must look
  like a theme's file (`/api/v1/…/<name>.woff2`, no `..`, never under `/api/v1/internal/`); the answer must be
  a 200 of at most `MAX_BYTES` that starts with the woff2 signature. Anything else is no face.
- a face read is served at `/libs/theme/<org>/<sha256>.woff2` (`<org>` is the organisation's slug, `_` for the
  instance's theme): the name holds the digest of the bytes, so they never change under it. The content host
  answers that path only with the bytes of a face the organisation's CURRENT theme declares and whose digest
  is the one asked (`file_of`); any other name, a face the theme does not declare included, is a 404.

The style of a page (`look.style`) then writes one `@font-face` per face served and `--g-font-title` (with
`--g-font-title-weight`), the variables the design system's stylesheet already uses for `h1`…`h6` and
`.g-title`. A theme without a title font changes nothing. Faces read are kept a few minutes (`KEPT_FOR`), so a
theme whose files change is seen again soon, and opening pages does not read them again each time.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Message

from ..logging import get_logger

logger = get_logger("tranibor.content")

#: The most a face may weigh: the enterprise edition's own cap for an uploaded font.
MAX_BYTES: Final = 512 * 1024
#: The most faces a font may have (the theme's schema).
MAX_FACES: Final = 8
#: The first four bytes of every woff2 file.
WOFF2: Final = b"wOF2"
#: How long a face read is kept, and how long a face that could not be read is not asked again.
KEPT_FOR: Final = 300.0
NOT_READ_FOR: Final = 30.0
#: How many paths are kept: a few themes' faces, at most `KEPT * MAX_BYTES` in memory.
KEPT: Final = 32

#: The family as the theme's schema allows it: nothing that ends a string or a declaration.
_FAMILY = re.compile(r"[A-Za-z0-9 _-]{1,40}")
#: A theme's file, served by this API (the resolved schema's asset, and the product's prefix), in woff2.
_SOURCE = re.compile(r"/api/v1/[A-Za-z0-9/_.-]{1,200}\.woff2")
_INTERNAL = "/api/v1/internal/"
#: `_` for the instance's theme, else an organisation's slug (`theme.ORG_SLUG`).
_KEY = re.compile(r"_|[a-z0-9][a-z0-9-]{0,62}")
#: What the content host answers for a face.
ROUTE: Final = re.compile(r"/libs/theme/(_|[a-z0-9][a-z0-9-]{0,62})/([0-9a-f]{64})\.woff2")
MEDIA_TYPE: Final = "font/woff2"


@dataclass(frozen=True, slots=True)
class Face:
    """A face the theme declares: its file, its weight, its style."""

    src: str
    weight: int
    style: str


@dataclass(frozen=True, slots=True)
class TitleFont:
    family: str
    weight: int
    faces: tuple[Face, ...]


@dataclass(frozen=True, slots=True)
class ServedFace:
    """A face the content host serves: where a page loads it from."""

    url: str
    weight: int
    style: str


def _weight(value: Any) -> int | None:
    return value if type(value) is int and 100 <= value <= 900 else None


def _source(value: Any) -> str | None:
    if not isinstance(value, str) or not _SOURCE.fullmatch(value) or value.startswith(_INTERNAL):
        return None
    return None if ".." in value.split("/") else value


def title_font(theme: Mapping[str, Any]) -> TitleFont | None:
    """The theme's title font, or none. As the design system's `toCss` does, a font with anything wrong (its
    family, its weight, one of its faces) is dropped whole, whoever provided the theme."""
    fonts = theme.get("fonts")
    font = fonts.get("title") if isinstance(fonts, Mapping) else None
    if not isinstance(font, Mapping):
        return None
    family, weight, given = font.get("family"), _weight(font.get("weight")), font.get("faces")
    if not isinstance(family, str) or not _FAMILY.fullmatch(family) or weight is None:
        return None
    if not isinstance(given, list) or len(given) > MAX_FACES:
        return None
    faces: list[Face] = []
    for face in given:
        if not isinstance(face, Mapping):
            return None
        src, face_weight, style = _source(face.get("src")), _weight(face.get("weight")), face.get("style")
        if src is None or face_weight is None or style not in ("normal", "italic"):
            return None
        faces.append(Face(src, face_weight, style))
    return TitleFont(family, weight, tuple(faces))


def key_of(slug: str | None) -> str | None:
    """The segment of a face's address that names whose theme it is: `_` for the instance's, else the slug."""
    if slug is None:
        return "_"
    return slug if slug != "_" and _KEY.fullmatch(slug) else None


def slug_of(key: str) -> str | None:
    return None if key == "_" else key


# ───────────────────────────── reading a face ─────────────────────────────

#: Reads a theme's file by its path on this API: its bytes on a 200, else none.
Reader = Callable[[str], Awaitable[bytes | None]]

_READER: list[Reader] = []
_READ: OrderedDict[str, tuple[float, bytes | None]] = OrderedDict()


def use_reader(reader: Reader | None) -> None:
    """Install how a face is read (`api_reader` at the start of the API; a test's own), or none: then no face
    is read and a page names the family alone. Forgets what was read."""
    _READER.clear()
    _READ.clear()
    if reader is not None:
        _READER.append(reader)


def api_reader(app: ASGIApp, api_url: str) -> Reader:
    """A GET of `path` through the whole application, as the console's browser makes it: under the API's own
    host, with no cookie, no token and no forwarded address. A body over `MAX_BYTES` is not kept."""
    host = (urlsplit(api_url).netloc or "localhost").encode("latin-1")

    async def read(path: str) -> bytes | None:
        scope: dict[str, Any] = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "root_path": "",
            "query_string": b"",
            "headers": [(b"host", host), (b"accept", MEDIA_TYPE.encode())],
            "client": None,
            "server": None,
            "state": {},
        }
        answered = asyncio.Event()
        asked = False
        status, size, chunks = 0, 0, list[bytes]()

        async def receive() -> Message:
            nonlocal asked
            if not asked:
                asked = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await answered.wait()
            return {"type": "http.disconnect"}

        async def send(message: Message) -> None:
            nonlocal status, size
            if message["type"] == "http.response.start":
                status = int(message["status"])
            elif message["type"] == "http.response.body":
                body = bytes(message.get("body", b""))
                size += len(body)
                if size <= MAX_BYTES:
                    chunks.append(body)

        async def asked_of_the_api() -> None:
            await app(scope, receive, send)

        try:
            # In a task of its own: what the application binds to its log context (a request id) stays there.
            await asyncio.create_task(asked_of_the_api())
        finally:
            answered.set()
        return b"".join(chunks) if status == 200 and size <= MAX_BYTES else None

    return read


def is_a_face(data: bytes | None) -> bool:
    """A woff2 file of at most `MAX_BYTES`."""
    return data is not None and len(data) <= MAX_BYTES and data.startswith(WOFF2)


async def read(src: str) -> bytes | None:
    """The bytes of a face the theme names, or none: kept `KEPT_FOR` seconds (`NOT_READ_FOR` when none)."""
    if _source(src) is None or not _READER:
        return None
    now = time.monotonic()
    kept = _READ.get(src)
    if kept is not None and kept[0] > now:
        _READ.move_to_end(src)
        return kept[1]
    try:
        data = await _READER[0](src)
    except Exception:
        logger.exception("content.theme_font_failed")
        data = None
    face = data if is_a_face(data) else None
    _READ[src] = (now + (KEPT_FOR if face is not None else NOT_READ_FOR), face)
    _READ.move_to_end(src)
    while len(_READ) > KEPT:
        _READ.popitem(last=False)
    return face


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def served_faces(font: TitleFont | None, slug: str | None) -> tuple[ServedFace, ...]:
    """The faces of `font` a page loads from the content host: those that could be read."""
    key = key_of(slug)
    if font is None or key is None:
        return ()
    served: list[ServedFace] = []
    for face in font.faces:
        data = await read(face.src)
        if data is not None:
            served.append(ServedFace(f"/libs/theme/{key}/{digest(data)}.woff2", face.weight, face.style))
    return tuple(served)


async def served_files(font: TitleFont | None, slug: str | None) -> dict[str, bytes]:
    """The faces of `font` by where a page loads them under `/libs/` (`theme/<org>/<sha256>.woff2`): what the
    render check serves the page it opens, as the content host would (S97-04)."""
    key = key_of(slug)
    if font is None or key is None:
        return {}
    files: dict[str, bytes] = {}
    for face in font.faces:
        data = await read(face.src)
        if data is not None:
            files[f"theme/{key}/{digest(data)}.woff2"] = data
    return files


async def file_of(theme: Mapping[str, Any], asked: str) -> bytes | None:
    """The bytes of the face of `theme`'s title font whose digest is `asked`, or none: a file the theme does
    not declare is never served, whatever its digest."""
    font = title_font(theme)
    for face in font.faces if font is not None else ():
        data = await read(face.src)
        if data is not None and digest(data) == asked:
            return data
    return None
