# SPDX-License-Identifier: Apache-2.0
"""The one way this API answers a stream (finding #4016)."""

from __future__ import annotations

from typing import Any

from sse_starlette.sse import EventSourceResponse

#: First message of a stream that may stay silent: a proxy forwards the headers with the first byte, and a
#: browser calls the stream open only then. A comment reaches no listener.
OPENING = {"comment": "open"}


class EventStream(EventSourceResponse):
    """Server-sent events that no proxy may compress: one that does (the console's own server on a local
    install) keeps every message until the stream closes."""

    def __init__(self, content: Any, **kwargs: Any) -> None:
        super().__init__(content, **kwargs)
        self.headers["Cache-Control"] = "no-store, no-transform"
