# SPDX-License-Identifier: Apache-2.0
"""The plugin versions that installations still use (S112-21)."""

from __future__ import annotations

from datetime import datetime

from ...config import Settings


async def forget(settings: Settings, *, now: datetime) -> int:
    """Remove the kept files of a version that nobody names any more, once a day.

    Called every minute by `passes`, on one replica at a time: keeping to once a day is this
    function's work. It opens its own database sessions. Returns how many
    versions it removed. Empty until S112-21.
    """
    return 0
