# SPDX-License-Identifier: Apache-2.0
"""The messages that wait for a person's phone to send them (S112-52)."""

from __future__ import annotations

from datetime import datetime

from ...config import Settings


async def expire(settings: Settings, *, now: datetime) -> int:
    """A claimed message whose lease ended is in doubt; one never claimed, an hour before its deadline,
    expired.

    Called every minute by `passes`, on one replica at a time. It opens its own database
    sessions. Returns how many it ended. Empty until S112-52.
    """
    return 0
