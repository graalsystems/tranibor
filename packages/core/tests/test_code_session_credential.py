"""Which credential a person's code session has (ADR 0344 §3, S104-02): the organisation's by default, the
person's own lent account when every condition holds. The function is alone here: no database, no gateway."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from tranibor_core.lent_choice import LentAccounts, LentChoice
from tranibor_core.placement import (
    LENT_AT_REST,
    LENT_NOT_FOR_THIS_PROJECT,
    MASKING_REQUIRED,
    NO_LENT_SUBSCRIPTION,
    PROJECT_SUBSCRIPTIONS_OFF,
    SUBSCRIPTION_NOT_FOR_TOOL,
    RunFacts,
    code_session_credential,
)
from tranibor_core.subscription_stop import SUBSCRIPTION_LOGIN_REQUIRED

NOW = datetime(2026, 12, 21, 12, tzinfo=UTC)
FACTS = RunFacts(backend="claude-code")


def decide(
    asked: str | None = None, *, tool: str = "claude-code", lent: LentAccounts | None = None, **more: Any
) -> Any:
    kwargs: dict[str, Any] = {
        "facts": FACTS,
        "shared": True,
        "project_subscriptions": "every_project",
        "lent": lent if lent is not None else _lent(serves="all"),
    }
    kwargs.update(more)
    return code_session_credential(tool=tool, asked=asked, person="u1", person_name="Ada", **kwargs)


def _lent(**choice: Any) -> LentAccounts:
    return LentAccounts({"anthropic": LentChoice(**choice)}, "p1", NOW)


def test_the_lent_account_serves_by_the_rule_and_when_asked() -> None:
    for asked in (None, "personal"):
        found = decide(asked)
        assert (found.credential, found.provider, found.obstacles) == ("subscription", "anthropic", ())


def test_the_organisation_s_key_is_the_default_and_the_choice_of_whoever_asks_for_it() -> None:
    assert decide("organisation").credential == "gateway"
    assert decide(lent=LentAccounts({}, "p1", NOW)).credential == "gateway"


@pytest.mark.parametrize(
    ("code", "kwargs"),
    [
        (PROJECT_SUBSCRIPTIONS_OFF, {"project_subscriptions": None}),
        (NO_LENT_SUBSCRIPTION, {"lent": LentAccounts({}, "p1", NOW)}),
        (LENT_NOT_FOR_THIS_PROJECT, {"lent": _lent(serves="projects", project_ids=frozenset({"other"}))}),
        (
            LENT_AT_REST,
            {
                "lent": _lent(
                    serves="all",
                    on_stop="organisation",
                    stopped_reason=SUBSCRIPTION_LOGIN_REQUIRED,
                    stopped_at=NOW - timedelta(minutes=1),
                )
            },
        ),
        (
            MASKING_REQUIRED,
            {"facts": RunFacts(backend="claude-code", guarded_calls=True, guard_required=True)},
        ),
    ],
)
def test_each_obstacle_is_a_code_a_person_reads(code: str, kwargs: dict[str, Any]) -> None:
    asked = decide("personal", **kwargs)
    assert asked.credential is None and asked.obstacles[0][0] == code and asked.obstacles[0][1]
    passed_over = decide(None, **kwargs)
    assert passed_over.credential == "gateway" and passed_over.obstacles[0][0] == code


def test_a_project_that_masks_yields_where_the_organisation_opens_every_project() -> None:
    masked = RunFacts(backend="claude-code", guarded_calls=True)
    assert decide("personal", facts=masked).credential == "subscription"
    assert (
        decide("personal", facts=masked, project_subscriptions="unmasked_projects").obstacles[0][0]
        == MASKING_REQUIRED
    )


def test_the_run_only_obstacles_do_not_apply() -> None:
    reserved = _lent(serves="all", reserve_percent=50)
    assert decide("personal", lent=reserved).credential == "subscription", "the reserve is for their runs"
    assert (
        decide(
            "personal", facts=RunFacts(backend="claude-code", denied_hosts=("api.anthropic.com",))
        ).credential
        == "subscription"
    )


def test_a_personal_space_needs_no_switch() -> None:
    assert (
        decide("personal", shared=False, project_subscriptions=None, lent=_lent()).credential
        == "subscription"
    )


def test_opencode_is_never_on_a_subscription() -> None:
    assert decide(tool="opencode").credential == "gateway"
    refused = decide("personal", tool="opencode")
    assert refused.credential is None and refused.obstacles[0][0] == SUBSCRIPTION_NOT_FOR_TOOL
