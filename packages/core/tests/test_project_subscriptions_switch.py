"""The organisation's switch `project_subscriptions` (ADR 0248 §6): off unless exactly `true`."""

from __future__ import annotations

import pytest
from tranibor_core.project_subscriptions_switch import ORG_SETTING, project_subscriptions_on


@pytest.mark.parametrize(
    ("settings", "on"),
    [
        (None, False),
        ({}, False),
        ({ORG_SETTING: False}, False),
        ({ORG_SETTING: "enabled"}, False),
        ({ORG_SETTING: 1}, False),
        ({ORG_SETTING: True}, True),
    ],
)
def test_the_switch_is_off_unless_it_is_exactly_true(settings: dict[str, object] | None, on: bool) -> None:
    assert project_subscriptions_on(settings) is on
