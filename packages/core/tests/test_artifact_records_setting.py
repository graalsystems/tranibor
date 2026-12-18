# SPDX-License-Identifier: Apache-2.0
"""`artifacts.records` (S97-09e, ADR 0314 §6): off unless an administrator turned it on."""

from __future__ import annotations

from tranibor_core.artifact_records_setting import CHOICES, DEFAULT, ORG_SETTING, records_enabled_of


def test_off_by_default_and_for_anything_but_on() -> None:
    assert (ORG_SETTING, CHOICES, DEFAULT) == ("artifacts.records", ("on", "off"), "off")
    assert records_enabled_of(None) is False
    assert records_enabled_of({}) is False
    assert records_enabled_of({"artifacts": {"records": "on"}}) is False
    for stored in ("off", "ON", True, "all", 1, None, ["on"], ""):
        assert records_enabled_of({ORG_SETTING: stored}) is False, stored
    assert records_enabled_of({ORG_SETTING: "on", "artifacts.pages": "off"}) is True
