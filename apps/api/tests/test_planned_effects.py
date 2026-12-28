"""Planned effects (ADR 0302): an action stores what its plan comes down to, and the plan is what the
approver reads."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from tranibor_api import effects, planned_effects
from tranibor_api.db.models import Action, Project
from tranibor_api.effects import EffectRefused
from tranibor_api.planned_effects import Plan, declare_planned_effect, expand, justified


@pytest.fixture
def planned() -> Iterator[list[dict[str, Any]]]:
    asked: list[dict[str, Any]] = []

    async def plan(_ctx: Any, params: dict[str, Any]) -> Plan:
        asked.append(params)
        calls = [{"effect": "check", "with": {"condition": "true", "reason": n}} for n in params["names"]]
        return Plan(effects=calls, summary="two calls")

    declare_planned_effect("test.plan", plan)
    yield asked
    planned_effects._PLANNERS.pop("test.plan")
    effects._EFFECTS.pop("test.plan", None)
    effects._POLICIES.pop("test.plan", None)


async def _expanded(*specs: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    action = Action(params={"who": "lea"}, decisions=[])
    return await expand(None, Project(slug="billing"), action, list(specs))  # type: ignore[arg-type]


async def test_a_planned_effect_is_replaced_where_it_stands(planned: list[dict[str, Any]]) -> None:
    first = {"effect": "connector.call", "with": {"connector": "c"}}
    found, summary = await _expanded(first, {"effect": "test.plan", "with": {"names": ["{{ params.who }}"]}})
    assert planned == [{"names": ["lea"]}], "its parameters are rendered with the action's"
    assert found == [first, {"effect": "check", "with": {"condition": "true", "reason": "lea"}}]
    assert summary == "two calls"


async def test_a_planned_call_leaves_as_the_plan_wrote_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """A plan writes what it read from a system: `{{ }}` in it is text."""
    call = {"effect": "connector.call", "with": {"connector": "c", "arguments": {"name": "{{ 1 + 1 }}"}}}

    async def plan(_ctx: Any, _params: dict[str, Any]) -> Plan:
        return Plan(effects=[call])

    monkeypatch.setitem(planned_effects._PLANNERS, "test.read", plan)
    [found], _ = await _expanded({"effect": "test.read"})
    assert effects.sent_with(found, {"params": {}, "effects": []}) == call["with"]


async def test_what_no_action_can_hold_is_refused(planned: list[dict[str, Any]]) -> None:
    for spec, why in (
        ({"effect": "test.plan", "with": {"names": []}}, "nothing to do"),
        ({"effect": "test.plan", "with": {"names": ["x"] * 51}}, "more than the 50"),
        ({"effect": "test.plan", "with": {"names": ["{{ effects[0].id }}"]}}, "parameter not found"),
        ({"effect": "test.plan", "compensate": {"effect": "check"}}, "takes no `compensate`"),
        ({"effect": "check", "compensate": {"effect": "test.plan"}}, "cannot compensate"),
    ):
        with pytest.raises(EffectRefused, match=why):
            await _expanded(spec)


async def test_a_planned_effect_never_plays_itself(planned: list[dict[str, Any]]) -> None:
    """A row written behind the API, with the planned effect left in it, runs nothing."""
    with pytest.raises(EffectRefused, match="when its action is proposed"):
        await effects.effect("test.plan")(None, {})  # type: ignore[arg-type]


async def test_two_plans_under_one_name_are_refused(planned: list[dict[str, Any]]) -> None:
    async def other(_ctx: Any, _params: dict[str, Any]) -> Plan:
        return Plan(effects=[])

    with pytest.raises(ValueError, match="already declared"):
        declare_planned_effect("test.plan", other)


def test_the_author_s_words_stay_whole_and_the_plan_is_what_is_cut() -> None:
    assert justified("Why.", "") == "Why."
    assert justified(None, "The plan.") == "The plan."
    long = justified("Why.", "x" * 5000)
    assert long is not None and len(long) == 4000
    assert long.startswith("Why.\n\nxxx") and long.endswith("read the effects)")
