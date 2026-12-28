# SPDX-License-Identifier: Apache-2.0
"""A customer's data written out as one archive (S112-45)."""

from __future__ import annotations

from datetime import datetime

from ...config import Settings


async def run(settings: Settings, *, now: datetime) -> int:
    """Take one export that waits, under a lease, and write it.

    Called every minute by `passes`, on one replica at a time. It opens its own database
    sessions. Returns how many it wrote. Empty until S112-45.
    """
    return 0
