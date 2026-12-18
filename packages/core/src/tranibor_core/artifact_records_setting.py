# SPDX-License-Identifier: Apache-2.0
"""Whether a page reaches its records in an organisation: the setting `artifacts.records` (S97-09e, ADR 0314
§6).

`on`: the console answers a page's request for a channel to the records its manifest declares (ADR 0314 §4).
`off` (the default): it does not, and the page's library says that records are not available here; the page
still runs as a page of today. Whatever the value, a page runs only where `artifacts.pages` lets it, a
restricted or tainted one never does (ADR 0301 §2), and a non-owner gets a channel only once the owner has
opened that revision (`services/artifact_records.py` of the API).

What `on` leaves open is ADR 0301's finding 5: a page that runs can send what it holds out through a WebRTC
data channel, which no browser engine blocks yet. A page with records holds what its readers wrote. So it is
an administrator's choice, made knowingly, and the product owner's rule is that it is turned on in production
only once the hostile-page suite is green in the three engines.

A key of `Organization.settings`, written as `artifacts.pages` is (`PATCH /orgs/{org}`, its administrator).
`records_enabled_of` is its ONE reader: the console's channel (`services/artifact_records.py`), the setting as
`GET /orgs` shows it, and what tells the assistant it may write records all ask it. An absent key is the
default, and a stored value that is not `on` is `off`, since a choice this build cannot read opens nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, get_args

#: The key of `Organization.settings` that holds the organisation's choice.
ORG_SETTING = "artifacts.records"
ArtifactRecords = Literal["on", "off"]
CHOICES: tuple[str, ...] = get_args(ArtifactRecords)
DEFAULT: ArtifactRecords = "off"


def records_enabled_of(settings: Mapping[str, Any] | None) -> bool:
    """Whether the organisation turned records on: its `Organization.settings` holds `on` under
    `ORG_SETTING`. False when it made no choice (no settings, no key, a null) and for any other value."""
    return (settings or {}).get(ORG_SETTING) == "on"
