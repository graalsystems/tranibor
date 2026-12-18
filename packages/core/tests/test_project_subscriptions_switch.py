"""The organisation's switch `project_subscriptions` (ADR 0248 §6, ADR 0303 §3): off unless it holds one."""

from __future__ import annotations

import pytest
from tranibor_core.project_subscriptions_switch import (
    ORG_SETTING,
    org_project_subscriptions,
    project_subscriptions_on,
)


@pytest.mark.parametrize(
    ("settings", "choice"),
    [
        (None, None),
        ({}, None),
        ({ORG_SETTING: False}, None),
        ({ORG_SETTING: "enabled"}, None),
        ({ORG_SETTING: 1}, None),
        ({ORG_SETTING: True}, "unmasked_projects"),
        ({ORG_SETTING: "unmasked_projects"}, "unmasked_projects"),
        ({ORG_SETTING: "every_project"}, "every_project"),
    ],
)
def test_the_switch_is_off_unless_it_holds_one_of_its_choices(
    settings: dict[str, object] | None, choice: str | None
) -> None:
    """`true`, the value named before there were two choices, is the narrower one, never `every_project`."""
    assert org_project_subscriptions(settings) == choice
    assert project_subscriptions_on(settings) is (choice is not None)
