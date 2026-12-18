# SPDX-License-Identifier: Apache-2.0
"""Whether a person's own subscription may serve a project that is not a personal space (ADR 0248 §6,
ADR 0303 §3).

ADR 0264 §2 lets a subscription serve such a project only under "an organisation switch of its own, off by
default". The organisation's setting `project_subscriptions` (a key of `Organization.settings`) is that
switch, written by its administrator with `PATCH /orgs/{org}`:

- absent: off. A stored value that is none of the two below reads as off, so it never turns the switch on;
- `unmasked_projects`: in the projects whose policy does not mask secrets. A subscription run's model calls do
  not cross the gateway, which is where secrets are masked (ADR 0084): a project that masks keeps its runs
  there. `true`, the value ADR 0248 named before ADR 0303, reads as this one, the narrower;
- `every_project`: in every project, and a lent subscription's run is then not masked where the project's
  policy masks. An organisation whose ceiling requires masking is never unmasked by it.

The orchestrator reads the key with the project's bundle and placement applies it (`tranibor_core.placement`);
a personal space's own runs need no switch (ADR 0264 §2, their owner's own work).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, Literal

#: The key of `Organization.settings` that holds the organisation's choice.
ORG_SETTING: Final = "project_subscriptions"

OrgProjectSubscriptions = Literal["unmasked_projects", "every_project"]
UNMASKED_PROJECTS: Final = "unmasked_projects"
EVERY_PROJECT: Final = "every_project"


def org_project_subscriptions(settings: Mapping[str, Any] | None) -> OrgProjectSubscriptions | None:
    """The organisation's choice, None when it made none (off)."""
    stored = (settings or {}).get(ORG_SETTING)
    if stored is True or stored == UNMASKED_PROJECTS:
        return "unmasked_projects"
    return "every_project" if stored == EVERY_PROJECT else None


def project_subscriptions_on(settings: Mapping[str, Any] | None) -> bool:
    """Whether the organisation turned the switch on, whichever projects it chose; absent, off."""
    return org_project_subscriptions(settings) is not None


__all__ = [
    "EVERY_PROJECT",
    "ORG_SETTING",
    "UNMASKED_PROJECTS",
    "OrgProjectSubscriptions",
    "org_project_subscriptions",
    "project_subscriptions_on",
]
