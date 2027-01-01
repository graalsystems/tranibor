# SPDX-License-Identifier: Apache-2.0
"""The real API and its content host behind the hostile page (`apps/web/e2e-pages/`, S95-15, ADR 0301).

The journeys of that folder write pages meant to escape their frame, open them in the console with real
browsers, and read what other servers received. This launcher starts the API on fakes (`TRANIBOR_FAKES=1`)
with a throwaway SQLite database, as `e2e_live_api.py` does, on one port and under two names: `localhost` is
the API and `127.0.0.1` is the content host, as in a local install. Around it, for the tests alone:

- `POST /e2e/pages` writes an artifact of the signed-in administrator, as Ask's tool does;
- every request whose address carries `e2e-canary`, or that a browser says it makes in advance
  (`Sec-Purpose`), is remembered, whichever name it came under: whether it carried a cookie, what it was
  answered, and the route that answered it, if one was reached. `GET /e2e/canaries` gives them and forgets
  them;
- every request that reaches an artifact's records (`/api/v1/artifacts/{id}/records/...`, S97-09d) is
  remembered with its method and what it was answered: what a page got through the console's relay.
  `GET /e2e/records` gives them and forgets them;
- `POST /e2e/interfaces` plays a turn of Ask whose answer shows the card of a fake MCP server, the page given
  (`e2e_pages_interface.py`, ADR 0353); `GET /e2e/interfaces` gives the calls that server received since, and
  forgets them;
- `POST /e2e/apps` installs an app of a new customer whose screen `reminders` is the partner's page given
  (`e2e_pages_app.py`, S112-41). What a browser sent to its gestures (`decisions`, `starts`) is remembered
  with its body and what it was answered: `GET /e2e/gestures` gives them and forgets them.

Usage: `uv run python tools/e2e_pages_api.py <port> <console URL>`. Never an install's entry point.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Receive, Scope, Send

    from tools import e2e_pages_app
    from tools.e2e_pages_interface import Cards
else:  # run as a script: its neighbour is beside it, not in a package
    import e2e_pages_app
    from e2e_pages_interface import Cards

ADMIN = "admin@northwind.dev"
#: The routes of an artifact's records, whoever asks them.
RECORDS = re.compile(r"^/api/v1/artifacts/[^/]+/records(/|$)")
ORG = "northwind"
#: The routes of an app that change something.
GESTURES = re.compile(r"^/api/v1/me/apps/[^/]+/[^/]+/(items/[^/]+/decisions|starts)$")


class Harness:
    """ASGI: the two addresses above, then the API as it ships."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.canaries: list[dict[str, Any]] = []
        self.records: list[dict[str, Any]] = []
        self.cards = Cards(app)
        self.gestures: list[dict[str, Any]] = []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in {"http", "websocket"}:
            headers = {key.decode(): value.decode() for key, value in scope["headers"]}
            tag = parse_qs(scope["query_string"].decode()).get("e2e-canary")
            if tag or "sec-purpose" in headers:
                await self._remember(tag[0] if tag else "in-advance", headers, scope, receive, send)
                return
            if scope["path"] == "/e2e/pages":
                await _answer(send, {"id": await _write(json.loads(await _body(receive)))})
                return
            if scope["path"] == "/e2e/interfaces":
                if scope["method"] == "GET":
                    await _answer(send, self.cards.reached())
                    return
                asked_for = json.loads(await _body(receive))
                card = await self.cards.discussion(asked_for["content"], asked_for.get("meta") or {}, ADMIN)
                await _answer(send, {"id": card})
                return
            if scope["path"] == "/e2e/apps":
                asked_for = json.loads(await _body(receive))
                await _answer(send, await e2e_pages_app.install(asked_for["page"]))
                return
            if scope["path"] == "/e2e/gestures":
                sent, self.gestures = self.gestures, []
                await _answer(send, sent)
                return
            if scope["type"] == "http" and GESTURES.match(scope["path"]):
                await self._gesture(scope, receive, send)
                return
            if scope["path"] == "/e2e/canaries":
                heard, self.canaries = self.canaries, []
                await _answer(send, heard)
                return
            if scope["path"] == "/e2e/records":
                asked, self.records = self.records, []
                await _answer(send, asked)
                return
            if scope["type"] == "http" and RECORDS.match(scope["path"]):
                await self._count(scope, receive, send)
                return
        await self.app(scope, receive, send)

    async def _remember(
        self, tag: str, headers: dict[str, str], scope: Scope, receive: Receive, send: Send
    ) -> None:
        canary: dict[str, Any] = {
            "tag": tag,
            "path": scope["path"],
            "cookie": "tranibor_session=" in headers.get("cookie", ""),
            "host": headers["host"],
            "purpose": headers.get("sec-purpose"),
            "site": headers.get("sec-fetch-site"),
            "status": None,
            "route": None,
        }
        self.canaries.append(canary)

        async def answered(message: Any) -> None:
            if message["type"] == "http.response.start":
                canary["status"] = message["status"]
                # The router writes it in the scope when a path is its own: absent, no handler ran.
                canary["route"] = getattr(scope.get("route"), "path", None)
            await send(message)

        await self.app(scope, receive, answered)

    async def _gesture(self, scope: Scope, receive: Receive, send: Send) -> None:
        body = await _body(receive)
        sent: dict[str, Any] = {"path": scope["path"], "body": json.loads(body or b"null"), "status": None}
        self.gestures.append(sent)
        given = False

        async def again() -> Any:
            nonlocal given
            if given:
                return await receive()
            given = True
            return {"type": "http.request", "body": body, "more_body": False}

        async def answered(message: Any) -> None:
            if message["type"] == "http.response.start":
                sent["status"] = message["status"]
            await send(message)

        await self.app(scope, again, answered)

    async def _count(self, scope: Scope, receive: Receive, send: Send) -> None:
        asked: dict[str, Any] = {"method": scope["method"], "path": scope["path"], "status": None}
        self.records.append(asked)

        async def answered(message: Any) -> None:
            if message["type"] == "http.response.start":
                asked["status"] = message["status"]
            await send(message)

        await self.app(scope, receive, answered)


async def _body(receive: Receive) -> bytes:
    body = b""
    while True:
        message = await receive()
        body += bytes(message.get("body", b""))
        if not message.get("more_body"):
            return body


async def _answer(send: Send, value: Any) -> None:
    headers = [(b"content-type", b"application/json")]
    await send({"type": "http.response.start", "status": 200, "headers": headers})
    await send({"type": "http.response.body", "body": json.dumps(value).encode()})


async def _write(what: dict[str, Any]) -> str:
    """One version of an artifact of the administrator, through the one function the tools write with."""
    from sqlalchemy import select, text
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.object_store import object_store
    from tranibor_api.services import person_artifacts

    clean = {"sources": [], "truncated": False, "tainted": False}
    async with session_scope(orgs="*") as session:
        # The function reads, then writes. On SQLite a transaction that turns from one to the other while
        # another request writes is refused at once ("database is locked"); one that starts as a writer waits.
        await session.execute(text("BEGIN IMMEDIATE"))
        org = (await session.execute(select(Organization).where(Organization.slug == ORG))).scalar_one()
        user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        head, _ = await person_artifacts.write_revision(
            session,
            object_store(),
            org_id=org.id,
            owner_user_id=user.id,
            # A discussion of its own each time: one holds 50 artifacts at most.
            origin=what["name"],
            name=what["name"],
            type_=what.get("type", "html"),
            data=what["content"].encode(),
            layout=what.get("layout", "page"),
            title=what["title"],
            provenance=what.get("provenance", clean),
        )
        return head.id


def main(argv: list[str]) -> None:
    port = int(argv[1]) if len(argv) > 1 else 8775
    os.environ |= {
        "TRANIBOR_PUBLIC_URL": argv[2] if len(argv) > 2 else "http://localhost:3500",
        "TRANIBOR_CONTENT_ORIGIN": f"http://127.0.0.1:{port}",
        "TRANIBOR_ENV": "test",
        "TRANIBOR_FAKES": "1",
        # `?as=<email>` signs in without an identity provider; refused outside dev and test.
        "TRANIBOR_DEV_LOGIN_ENABLED": "true",
        "TRANIBOR_DEV_ADMIN_EMAILS": ADMIN,
        "TRANIBOR_BOOTSTRAP_ORG": ORG,
        "TRANIBOR_BOOTSTRAP_ORG_NAME": "Northwind",
        "TRANIBOR_BOOTSTRAP_ADMINS": ADMIN,
    }
    with tempfile.TemporaryDirectory(prefix="tranibor-e2e-pages-") as folder:
        os.environ["TRANIBOR_DATABASE_URL"] = f"sqlite+aiosqlite:///{Path(folder) / 'tranibor.db'}"

        import uvicorn
        from tranibor_api.main import app

        # Longer than the pauses of the suite: at uvicorn's 5 seconds, the console's server sometimes reused a
        # connection as this one closed it, and the request was lost (`socket hang up`).
        config = uvicorn.Config(
            Harness(app), host="127.0.0.1", port=port, log_level="warning", timeout_keep_alive=120
        )
        asyncio.run(uvicorn.Server(config).serve())


if __name__ == "__main__":
    main(sys.argv)
