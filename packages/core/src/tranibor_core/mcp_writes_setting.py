# SPDX-License-Identifier: Apache-2.0
"""How many writes a person may make a day through the MCP and A2A doors: the organisation's setting
`mcp_writes_per_day` (ADR 0030, amended on 2027-01-01).

One key of `Organization.settings`, written by `PATCH /orgs/{org}` (its administrator, audited in
`org.update`). An absent key is the default, and so is a stored value this build cannot read. A machine
account does not read it: it carries its own budget (ADR 0131), with the same default and the same maximum.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

#: The key of `Organization.settings` that holds the organisation's choice.
ORG_SETTING: Final = "mcp_writes_per_day"
#: Several assistants work at once under one person's name; a loop still stops the same day.
DEFAULT: Final = 500
MAXIMUM: Final = 10_000


def mcp_writes_per_day_of(settings: Mapping[str, Any] | None) -> int:
    """The organisation's limit, within `1..MAXIMUM`, else the default."""
    stored = (settings or {}).get(ORG_SETTING)
    if isinstance(stored, bool) or not isinstance(stored, int) or not 1 <= stored <= MAXIMUM:
        return DEFAULT
    return stored


__all__ = ["DEFAULT", "MAXIMUM", "ORG_SETTING", "mcp_writes_per_day_of"]
