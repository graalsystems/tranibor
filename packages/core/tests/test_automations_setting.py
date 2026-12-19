# SPDX-License-Identifier: Apache-2.0
"""`automations` (ADR 0334 §8, S102-10): off unless an administrator turned it on."""

from __future__ import annotations

from tranibor_core.automations_setting import (
    CHOICES,
    DEFAULT,
    ORG_SETTING,
    automations_enabled_of,
    automations_of,
)


def test_off_by_default_and_for_anything_but_on() -> None:
    assert (ORG_SETTING, CHOICES, DEFAULT) == ("automations", ("on", "off"), "off")
    assert automations_enabled_of(None) is False
    assert automations_enabled_of({}) is False
    assert automations_of(None) == "off"
    for stored in ("off", "ON", True, "all", 1, None, ["on"], "", {"on": True}):
        assert automations_enabled_of({ORG_SETTING: stored}) is False, stored
        assert automations_of({ORG_SETTING: stored}) == "off", stored
    assert automations_enabled_of({ORG_SETTING: "on", "artifacts.records": "off"}) is True
    assert automations_of({ORG_SETTING: "on"}) == "on"
