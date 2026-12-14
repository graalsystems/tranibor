# SPDX-License-Identifier: Apache-2.0
"""What an organisation lets its members share of their artifacts: the setting `artifacts.sharing` (ADR 0295
§10, S95-05).

Three values. `all` (the default): any revision may be shared. `not_restricted`: a revision written after a
restricted read (ADR 0114) is never shared. `off`: nothing is.

It is a key of `Organization.settings`. The API writes it (`PATCH /orgs/{org}`, its administrator) and what
shares an artifact reads it through this module, so they never disagree on its name or its values. An absent
key reads as the default (`all`): the organisation made no choice. A key that is set to anything but the
three reads as `off`: a choice this build cannot read is never read as the widest one.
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
    """The organisation's choice; `all` when it made none (the key is absent or null), `off` when the stored
    value is not one of the three."""
    found = (settings or {}).get(ORG_SETTING)
    if found is None:
        return DEFAULT
    if found == "all":
        return "all"
    if found == "not_restricted":
        return "not_restricted"
    return "off"
