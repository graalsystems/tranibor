# SPDX-License-Identifier: Apache-2.0
"""What a page served without its scripts may still make a browser fetch, taken out of it (ADR 0374).

The policy of an inert page (`headers.inert_headers`) governs every request but the ones it cannot:
Chromium and WebKit open a `preconnect` or `dns-prefetch` hint of a `<link>` whatever the policy says
(ADR 0301, the measurements of its three browsers), and a host name carries bytes. A page without scripts
needs no `<link>` at all (its styles are inline, its images and fonts are `data:`), so none is left: the
element is renamed. So are `srcdoc`, whose escaped markup would be parsed as a document of its own, and
`http-equiv`, which can turn a browser's name resolution of links back on.

The replacements are textual: a tag or an attribute is only that when its letters stand in the document
as they are, so no spelling of one is missed. A page's text that writes these words is shown with an `x-`
in it, which is the price.
"""

from __future__ import annotations

import re

_LINK = re.compile(r"<(?=link)", re.IGNORECASE)
_ATTRIBUTES = re.compile(r"(?=srcdoc|http-equiv)", re.IGNORECASE)


def without_hints(document: bytes) -> bytes:
    """`document` as UTF-8, with no element or attribute that makes a browser connect by itself."""
    # Decoded and encoded again: a byte order mark would give the browser another encoding than the one the
    # replacements were made in.
    text = document.decode("utf-8", "replace").replace("\ufeff", "")
    return _ATTRIBUTES.sub("x-", _LINK.sub("<x-", text)).encode("utf-8")
