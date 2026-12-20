# SPDX-License-Identifier: Apache-2.0
"""Which pages and diagrams a model wrote run for an organisation: the setting `artifacts.pages` (ADR 0301
points 2 and 11, S95-15).

`off`: none, each is a download again. `not_sourced` (the default): those whose recorded provenance names no
source outside the discussion; an `html` page refused only for its sources opens inert, none of its
scripts run (ADR 0338 §5). `all`: those written from such sources as well. Whatever the value, a page
runs only where the deployment declares a content origin, and a restricted, tainted, handed or unrecorded one
never does (`services/artifact_pages.py` of the API). A key of `Organization.settings`, read and written as
`artifacts.sharing` is (`tranibor_core.artifact_sharing`): an absent key is the default, and a stored value
that is none of the three is `off`, since a choice this build cannot read never runs anything.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, get_args

#: The key of `Organization.settings` that holds the organisation's choice.
ORG_SETTING = "artifacts.pages"
ArtifactPages = Literal["all", "not_sourced", "off"]
CHOICES: tuple[str, ...] = get_args(ArtifactPages)
DEFAULT: ArtifactPages = "not_sourced"


def artifact_pages_of(settings: Mapping[str, Any] | None) -> ArtifactPages:
    """The organisation's choice; `not_sourced` when it made none, `off` when the stored value is not one."""
    found = (settings or {}).get(ORG_SETTING)
    if found is None:
        return DEFAULT
    if found == "all":
        return "all"
    if found == "not_sourced":
        return "not_sourced"
    return "off"
