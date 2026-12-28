# SPDX-License-Identifier: Apache-2.0
"""One gesture of an app done once, whatever the network repeats (S112-26)."""

from __future__ import annotations

from datetime import datetime

from ...config import Settings


async def purge(settings: Settings, *, now: datetime) -> int:
    """Delete the rows of `app_requests` older than seven days.

    Called every minute by `passes`, on one replica at a time. It opens its own database
    sessions. Returns how many it deleted. Empty until S112-26.
    """
    return 0
