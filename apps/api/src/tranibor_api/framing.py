# SPDX-License-Identifier: Apache-2.0
"""No other site frames an answer of the API (ADR 0301, found beside its design review).

The console never frames the API: a file it shows is an object URL of bytes it read, and a page is served by
the content host (`content/`), which writes its own policy, outside the middleware that calls this. An answer
that carries no `Content-Security-Policy` of its own is given `frame-ancestors 'none'` and its older form,
`X-Frame-Options: DENY`, so that a stored file or a JSON answer read with the person's cookie cannot be laid
under another site's page. An answer that writes its own policy keeps it whole: its route chose who may frame
it."""

from __future__ import annotations

from typing import Final

from starlette.datastructures import MutableHeaders

#: What an answer without a policy of its own is given.
NEVER_FRAMED: Final = "frame-ancestors 'none'"


def never_framed(headers: MutableHeaders) -> None:
    """Adds the refusal to be framed, and `nosniff`, to an answer that does not say otherwise."""
    if "content-security-policy" not in headers:
        headers["Content-Security-Policy"] = NEVER_FRAMED
        headers["X-Frame-Options"] = "DENY"
    headers.setdefault("X-Content-Type-Options", "nosniff")


__all__ = ["NEVER_FRAMED", "never_framed"]
