# SPDX-License-Identifier: Apache-2.0
"""Who creates a project in an organisation: its switch `project_creation` (ADR 0382, S100-11).

`admins` (the default): its administrators. `members`: every person of the organisation, who owns what they
create. A key of `Organization.settings`, written by `PATCH /orgs/{org}`; an absent key, or a stored value
outside the two, reads as the default."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

#: The key of `Organization.settings` that holds the organisation's choice.
ORG_SETTING = "project_creation"
ProjectCreation = Literal["admins", "members"]


def project_creation_of(settings: Mapping[str, Any] | None) -> ProjectCreation:
    return "members" if (settings or {}).get(ORG_SETTING) == "members" else "admins"
