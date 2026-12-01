# SPDX-License-Identifier: Apache-2.0
"""Who may start a workflow from a discussion: the organisation switch `start_workflows` (ADR 0158, amended;
S63-60).

Two values. `person` (the default): a discussion may propose any workflow its person may start (they hold
`item:control` on the project) and the workflow has not hidden itself with `metadata.requestable: false`.
`bound`: a discussion proposes a launch only through a need an administrator bound to a workflow, which is
how discussions behaved before the amendment.

It is a key of `Organization.settings`. The API writes it (`PATCH /orgs/{org}`, its administrator) and the
discussion's tools read it through this module, so they never disagree on its name or its values. An absent
key, or a stored value outside the two, reads as the default (`person`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, get_args

#: The key of `Organization.settings` that holds the organisation's choice.
ORG_SETTING = "start_workflows"
StartWorkflows = Literal["person", "bound"]
CHOICES: tuple[str, ...] = get_args(StartWorkflows)
DEFAULT: StartWorkflows = "person"


def start_workflows_of(settings: Mapping[str, Any] | None) -> StartWorkflows:
    """The organisation's choice; `person` when it made none or the stored value is not a choice."""
    found = (settings or {}).get(ORG_SETTING)
    return "bound" if found == "bound" else DEFAULT
