# SPDX-License-Identifier: Apache-2.0
"""Whether a person's recipe may name tools in an organisation: the setting `automations` (ADR 0334 §8,
S102-10).

`on`: a recipe's `tools` are open (ADR 0334 §1): the house assistant proposes a make that names the
operations its script calls through the tool bridge, and such a recipe runs, by hand, again or on its
schedule. `off` (the default): `make` stays as it was before ADR 0334, a script on the discussion's files
with no network and no tool; a make, a run again or a schedule that names `tools` is refused before
anything starts (403 `automations_off`), and the house assistant is told not to propose one. An
administrator's grants of a service connector's reads to members' automations (`automation_grants`, ADR 0334
§10) are kept, and take effect only while the setting is `on`.

A key of `Organization.settings`, written as `artifacts.records` is (`PATCH /orgs/{org}`, its
administrator, audited in `org.update`). `automations_enabled_of` is its ONE reader: the start of a recipe
run (`recipe_tools.check_at_start` of the API), its schedule, the tools a run is offered, what the house
assistant is told, and the setting as `GET /orgs` and the automation's page show it. An absent key is the
default, and a stored value that is not `on` is `off`, since a choice this build cannot read opens nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, get_args

#: The key of `Organization.settings` that holds the organisation's choice.
ORG_SETTING = "automations"
Automations = Literal["on", "off"]
CHOICES: tuple[str, ...] = get_args(Automations)
DEFAULT: Automations = "off"


def automations_enabled_of(settings: Mapping[str, Any] | None) -> bool:
    """Whether the organisation opened its members' recipes to tools: its `Organization.settings` holds `on`
    under `ORG_SETTING`. False when it made no choice (no settings, no key, a null) and for any other
    value."""
    return (settings or {}).get(ORG_SETTING) == "on"


def automations_of(settings: Mapping[str, Any] | None) -> Automations:
    """The setting as it is shown: `on` or `off`."""
    return "on" if automations_enabled_of(settings) else "off"
