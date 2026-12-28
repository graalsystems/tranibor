# SPDX-License-Identifier: Apache-2.0
"""The files a person of an app sends before the work item that holds them (S112-26)."""

from __future__ import annotations

from datetime import datetime

from ...config import Settings


async def purge(settings: Settings, *, now: datetime) -> int:
    """Delete the uploads whose hour is over, their stored bytes included.

    Called every minute by `passes`, on one replica at a time. It opens its own database
    sessions. Returns how many it deleted. Empty until S112-26.
    """
    return 0
