# SPDX-License-Identifier: Apache-2.0
"""The closed lists of who holds a work item, and of how it changes hands (ADR 0247, ADR 0403)."""

from __future__ import annotations

#: How a work item is held (ADR 0247 §2): `offered` names a person and gives nothing; `accepted` is set by
#: the person themself, from their own session. Nobody holds it: the four columns are null together.
RESPONSIBLE_STATES = ("offered", "accepted")
#: The door or the gesture that named the holder (ADR 0247 §4, §7, §8): `door` for the console, REST, MCP
#: and a personal space at birth; `launch` and `event` for a confirmed launch or event proposal; `trigger`
#: for an HTTP trigger's pointer; `tracker` for a forge assignee with a proven link; then the gestures;
#: `default` for the project's own rule when nobody was named (ADR 0403).
RESPONSIBLE_SOURCES = (
    "door",
    "claim",
    "handover",
    "assign",
    "tracker",
    "trigger",
    "launch",
    "event",
    "default",
)
#: What one row of `work_item_responsibility` records (ADR 0247 §4, §6, §7): a gesture of the table of §4,
#: or `birth` when a door names the holder as the work item is created; `default` when the project's rule
#: gives an open item nobody held, `expire` when an offer was not accepted in time (ADR 0403). Not a database
#: check: a later gesture is a new value, not a migration.
RESPONSIBILITY_GESTURES = (
    "birth",
    "claim",
    "handover",
    "assign",
    "accept",
    "refuse",
    "release",
    "default",
    "expire",
)
