# SPDX-License-Identifier: Apache-2.0
"""Whether a page or a diagram a model wrote runs for an organisation: the setting `artifacts.pages` (ADR 0296
point 11, S95-15).

`on` (the default): it runs, where the deployment declares a content origin and the revision may run. `off`:
it is a download again, for everyone. A key of `Organization.settings`, read and written as
`artifacts.sharing` is (`tranibor_core.artifact_sharing`): an absent key is the default, and a stored value
that is neither is `off`, since a choice this build cannot read never runs anything.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

#: The key of `Organization.settings` that holds the organisation's choice.
ORG_SETTING = "artifacts.pages"
ArtifactPages = Literal["on", "off"]


def artifact_pages_of(settings: Mapping[str, Any] | None) -> ArtifactPages:
    """The organisation's choice; `on` when it made none, `off` when the stored value is not one."""
    found = (settings or {}).get(ORG_SETTING)
    return "on" if found is None or found == "on" else "off"
