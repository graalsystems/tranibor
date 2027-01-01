# SPDX-License-Identifier: Apache-2.0
"""The console's own server does nothing with the visitor's session (S95-15, #3139).

Chromium lets any page make it fetch a console page in advance, as a navigation that carries the session
cookie. The API refuses such a request (`origin_guard`); the console's server needs no such guard because a
page it draws reads no session and asks the API one public route, the theme, without the cookie
(`apps/web/tests/served-theme-server.test.ts`). `/api/v1` is relayed with its headers, so the API decides.

A module that reads the request on the server, or a route handler, is therefore listed here with why it is
harmless. One that would act for the visitor needs the API's guard first.
"""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "apps" / "web" / "src"
READS_THE_REQUEST = {
    "app/layout.tsx": "the nonce, the embedded and app flags and the language",
    "lib/served-theme-server.ts": "the remembered organisation and the host, for a public theme",
    "proxy.ts": "the path, for the content policy",
}
HANDLERS = "app/api/v1/mock-theme-assets/"
#: A handler outside the demo's: it takes no request at all, and answers from the server's own settings.
PUBLIC_HANDLERS = {
    "app/.well-known/assetlinks.json/route.ts": "which application may open this host's links (S112-54)",
}
SERVER_ONLY = re.compile(r"""from "next/(?:headers|server)"|^\s*["']use server["']""", re.MULTILINE)


def test_what_the_consoles_server_reads_of_a_request_is_listed() -> None:
    sources = {path.relative_to(SRC).as_posix(): path for path in SRC.rglob("*.ts*")}
    texts = {name: path.read_text(encoding="utf-8") for name, path in sources.items()}
    reading = {name for name, text in texts.items() if SERVER_ONLY.search(text)}
    assert {name for name in reading if not name.startswith(HANDLERS)} == set(READS_THE_REQUEST)
    assert all(re.search(r"[a-z]+_session\b", texts[name]) is None for name in reading)
    handlers = [name for name in sources if re.fullmatch(r"(?:.*/)?route\.tsx?", name)]
    others = {name for name in handlers if not name.startswith(HANDLERS)}
    assert handlers and others == set(PUBLIC_HANDLERS), "the demo's pictures and the listed public files"
    assert all("export function GET()" in texts[name] for name in others), "none takes the request"
