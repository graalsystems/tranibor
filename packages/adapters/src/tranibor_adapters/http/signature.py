# SPDX-License-Identifier: Apache-2.0
"""How the platform signs what it posts to a receiver of the organisation's (ADR 0137, ADR 0294 §5).

`t=<unix>,v1=<hex HMAC-SHA256 of "<t>.<body>">`: the receiver recomputes it over the bytes it read, and
refuses a `t` too old. One spelling for a task's delivery and for a notice, so a receiver checks both alike.
"""

from __future__ import annotations

import hashlib
import hmac
import time


def signature(secret: str, body: bytes, *, now: float | None = None) -> str:
    """The value of the `Signature` header over `body`."""
    stamp = str(int(now if now is not None else time.time()))
    digest = hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"t={stamp},v1={digest}"
