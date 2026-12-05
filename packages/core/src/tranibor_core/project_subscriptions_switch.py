# SPDX-License-Identifier: Apache-2.0
"""Whether a person's own subscription may serve a project that is not a personal space (ADR 0248 §6).

A step of a shared project placed at its accepted responsible person's runner runs on that person's own
subscription, and ADR 0264 §2 lets a subscription serve a project that is not a personal space only under
"an organisation switch of its own, off by default". The organisation's setting `project_subscriptions`
(a key of `Organization.settings`) is that switch. It is `true` or absent, and absent is off: a stored value
that is not exactly `true` reads as off, so it never turns the switch on.

The switch is not offered yet: the legal reading ADR 0248 §7 owes is not recorded, so nothing in the platform
writes the key (`PATCH /orgs/{org}` refusing it, 409 `legal_reading_owed`, is the story that lifts it). The
orchestrator reads the key with the project's bundle and placement applies it (`tranibor_core.placement`);
a personal space's own runs need no switch (ADR 0264 §2, their owner's own work).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

#: The key of `Organization.settings` that holds the organisation's choice.
ORG_SETTING: Final = "project_subscriptions"


def project_subscriptions_on(settings: Mapping[str, Any] | None) -> bool:
    """`True` only when the organisation turned the switch on; absent or anything else, off."""
    return (settings or {}).get(ORG_SETTING) is True


__all__ = ["ORG_SETTING", "project_subscriptions_on"]
