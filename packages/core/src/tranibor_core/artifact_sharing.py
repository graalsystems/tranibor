# SPDX-License-Identifier: Apache-2.0
"""What an organisation lets its members share of their artifacts: the setting `artifacts.sharing` (ADR 0295
§10, S95-05).

Three values. `all` (the default): any revision may be shared. `not_restricted`: a revision written after a
restricted read (ADR 0114) is never shared. `off`: nothing is.

It is a key of `Organization.settings`. The API writes it (`PATCH /orgs/{org}`, its administrator) and what
shares an artifact reads it through this module, so they never disagree on its name or its values. An absent
key, or a stored value outside the three, reads as the default (`all`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, get_args

#: The key of `Organization.settings` that holds the organisation's choice.
ORG_SETTING = "artifacts.sharing"
ArtifactSharing = Literal["all", "not_restricted", "off"]
CHOICES: tuple[str, ...] = get_args(ArtifactSharing)
DEFAULT: ArtifactSharing = "all"


def artifact_sharing_of(settings: Mapping[str, Any] | None) -> ArtifactSharing:
    """The organisation's choice; `all` when it made none or the stored value is not a choice."""
    found = (settings or {}).get(ORG_SETTING)
    if found == "not_restricted":
        return "not_restricted"
    if found == "off":
        return "off"
    return DEFAULT
