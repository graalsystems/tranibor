# SPDX-License-Identifier: Apache-2.0
"""A page's address stays out of what this process writes (ADR 0301 point 6, finding 8).

`/s/<token>` and `/p/<token>` open a page for as long as the token lives, so a line that holds one hands the
page to whoever reads the logs. The content host logs the family of a path and never the path, but it is not
the only writer: the server under it writes an access line of its own, and a request whose `Host` a proxy
rewrote is an ordinary request of the API, logged and counted with its path. Both are cut here by the shape
of the address, whatever the host and however the process was started.

What it cannot cut: a token written alone, without its `/s/` or `/p/`.

No import from the rest of the API: `logging.py` calls this module.
"""

from __future__ import annotations

import logging
import re
from typing import Any

#: `/s/` and `/p/`, as they are or percent-encoded: the server's access line holds the path as it was sent,
#: and the decoded one is what opens the page.
_DOOR = r"(?:/|%2[fF])(?:[sp]|%7[03])(?:/|%2[fF])"
#: An address at the start of a text, of a quoted or spaced value, or after a URL's host.
_ADDRESS = re.compile(rf"""(^|[\s"'`(<=]|://[^/\s"']*)(/*{_DOOR}/*)[^\s"'`]+""")
#: The same behind a prefix (a `root_path`, a proxy's): there only what is long enough to be a token, since
#: `p` and `s` may be the slug of a project in a path of the API.
_LONG = re.compile(rf"({_DOOR})[A-Za-z0-9_.-]{{40,}}")
#: Where uvicorn writes a path: the access line; a WebSocket's, and an error's; the scope at `trace` level.
SERVER_LOGGERS = ("uvicorn.access", "uvicorn.error", "uvicorn.asgi")


def redact(text: str) -> str:
    """`text` with `{token}` in place of what follows `/s/` or `/p/` in each page address it holds."""
    return _LONG.sub(r"\1{token}", _ADDRESS.sub(r"\1\2{token}", text))


def _redact_argument(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict | bytes):
        written = str(value)
        shown = redact(written)
        return value if shown == written else shown
    return value


class PageAddressFilter(logging.Filter):
    """Redacts a record's arguments one by one, keeping their number: uvicorn's access formatter reads the
    five of its line by position."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_redact_argument(value) for value in record.args)
        return True


def keep_addresses_out_of_server_logs() -> None:
    """Called where the application is built, so it holds for every way to start it: the image's command, an
    override of it, `--reload`, several workers. A filter is a logger's own: uvicorn's configuration, which
    replaces handlers, leaves it. Calling it again adds nothing."""
    for name in SERVER_LOGGERS:
        logger = logging.getLogger(name)
        if not any(isinstance(entry, PageAddressFilter) for entry in logger.filters):
            logger.addFilter(PageAddressFilter())
