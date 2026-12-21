# SPDX-License-Identifier: Apache-2.0
"""Whether a person may open a code session on an organisation's projects, and with what limits: the settings
`code_sessions`, `code_session_budget_usd` and `code_session_max_hours` (ADR 0344 §2, §4, S104-02).

`on`: a person with the developer role on a project may open a code session there (`POST /me/code-sessions`):
their coding CLI under a key of its own, capped and short-lived, or under their own lent AI account. `off`
(the default): every such request is refused (403 `code_sessions_off`). The deployment's own switch
(`TRANIBOR_CODE_SESSIONS`) is the first lock: where it is off the routes are not there at all.

Three keys of `Organization.settings`, written as `automations` is (`PATCH /orgs/{org}`, its administrator,
audited in `org.update`). Each has ONE reader below: an absent key is the default, and a stored value that is
not readable is the default too (`off` for the switch: a choice this build cannot read opens nothing).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, Literal, get_args

#: The keys of `Organization.settings` that hold the organisation's choices.
ORG_SETTING: Final = "code_sessions"
BUDGET_SETTING: Final = "code_session_budget_usd"
MAX_HOURS_SETTING: Final = "code_session_max_hours"

CodeSessions = Literal["on", "off"]
CHOICES: Final[tuple[str, ...]] = get_args(CodeSessions)
DEFAULT: Final[CodeSessions] = "off"

#: The cap of the model key a session mints (USD), what it is when the organisation says nothing, and the
#: most an organisation may allow.
DEFAULT_BUDGET_USD: Final = 20.0
MAX_BUDGET_USD: Final = 500.0
#: How long a session lasts at most (hours), by default and at most.
DEFAULT_MAX_HOURS: Final = 8
MAX_HOURS: Final = 12


def code_sessions_enabled_of(settings: Mapping[str, Any] | None) -> bool:
    """Whether the organisation opened code sessions to its people: `on` under `ORG_SETTING`. False for no
    choice and for any other value."""
    return (settings or {}).get(ORG_SETTING) == "on"


def code_sessions_of(settings: Mapping[str, Any] | None) -> CodeSessions:
    """The setting as it is shown: `on` or `off`."""
    return "on" if code_sessions_enabled_of(settings) else "off"


def code_session_budget_usd_of(settings: Mapping[str, Any] | None) -> float:
    """The cap of a session's key, in USD: the organisation's, within `(0, MAX_BUDGET_USD]`, else 20."""
    stored = (settings or {}).get(BUDGET_SETTING)
    if isinstance(stored, bool) or not isinstance(stored, int | float) or not 0 < stored <= MAX_BUDGET_USD:
        return DEFAULT_BUDGET_USD
    return float(stored)


def code_session_max_hours_of(settings: Mapping[str, Any] | None) -> int:
    """How long a session lives at most, in hours: the organisation's, within `1..MAX_HOURS`, else 8."""
    stored = (settings or {}).get(MAX_HOURS_SETTING)
    if isinstance(stored, bool) or not isinstance(stored, int) or not 1 <= stored <= MAX_HOURS:
        return DEFAULT_MAX_HOURS
    return stored


__all__ = [
    "BUDGET_SETTING",
    "CHOICES",
    "DEFAULT",
    "DEFAULT_BUDGET_USD",
    "DEFAULT_MAX_HOURS",
    "MAX_BUDGET_USD",
    "MAX_HOURS",
    "MAX_HOURS_SETTING",
    "ORG_SETTING",
    "CodeSessions",
    "code_session_budget_usd_of",
    "code_session_max_hours_of",
    "code_sessions_enabled_of",
    "code_sessions_of",
]
