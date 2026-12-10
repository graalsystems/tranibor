"""S4-08: the platform's own model calls carry a stable, cacheable prefix (ADR 0189)."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from typing import Any

import pytest
from tranibor_core.prompt_cache import MAX_BREAKPOINTS, anthropic_family, cache_counters, with_prompt_cache
from tranibor_core.prompt_loop import LoopRequest, LoopTool

SYSTEM = "You are the Tranibor assistant. " + "Follow the house rules. " * 40
CLAUDE = "anthropic/claude-sonnet-5"
EPHEMERAL = {"type": "ephemeral"}


def _tool(name: str) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "parameters": {"type": "object"}}}


def _body(model: str, question: str, system: str = SYSTEM) -> dict[str, Any]:
    return {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": question}],
        "tools": [_tool("zeta"), _tool("alpha")],
    }


def _prefix(body: dict[str, Any]) -> str:
    """Everything the provider caches: the tools, then the leading system blocks."""
    system = [m for m in body["messages"] if m["role"] == "system"]
    return json.dumps({"tools": body["tools"], "system": system}, sort_keys=True)


def test_the_system_block_carries_the_breakpoint_and_covers_the_tools() -> None:
    body = with_prompt_cache(_body(CLAUDE, "q"))
    assert [t["function"]["name"] for t in body["tools"]] == ["alpha", "zeta"], "tools sorted by name"
    assert not any("cache_control" in t for t in body["tools"]), (
        "tools come first: the system mark covers them"
    )
    system, user = body["messages"]
    assert system["content"] == [{"type": "text", "text": SYSTEM, "cache_control": EPHEMERAL}]
    assert user["content"] == "q", "the volatile question stays after the breakpoint, unmarked"


def test_the_prefix_is_identical_across_two_calls_with_different_volatile_input() -> None:
    first = with_prompt_cache(_body(CLAUDE, "What is the status of run 7?"))
    second = with_prompt_cache(_body(CLAUDE, "Summarise item 42 at 2026-11-18T10:00Z"))
    assert _prefix(first) == _prefix(second)
    assert first["messages"][1] != second["messages"][1]


def test_a_timestamp_in_the_system_prompt_breaks_the_prefix() -> None:
    """The guard itself: a stamp in the prefix makes two calls differ (the test above would go red)."""
    stamped = [
        with_prompt_cache(_body(CLAUDE, "q", f"{SYSTEM}\nNow: {datetime(2026, 11, 18, 10, m, tzinfo=UTC)}"))
        for m in (0, 1)
    ]
    assert _prefix(stamped[0]) != _prefix(stamped[1])


def test_tool_order_does_not_move_the_prefix() -> None:
    one, two = _body(CLAUDE, "q"), _body(CLAUDE, "q")
    two["tools"].reverse()
    assert _prefix(with_prompt_cache(one)) == _prefix(with_prompt_cache(two))


@pytest.mark.parametrize("model", ["platform/cheap", "openai/gpt-5", "gemini/gemini-3-pro", "gpt-4o"])
def test_other_providers_get_no_cache_field(model: str) -> None:
    body = with_prompt_cache(_body(model, "q"))
    assert "cache_control" not in json.dumps(body)
    assert body["messages"][0]["content"] == SYSTEM, "the system text is left as a plain string"


def test_a_gateway_alias_is_cached_only_when_the_deployment_names_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRANIBOR_PROMPT_CACHE_MODELS", raising=False)
    assert "cache_control" not in json.dumps(with_prompt_cache(_body("platform/standard", "q")))
    monkeypatch.setenv("TRANIBOR_PROMPT_CACHE_MODELS", "platform/strong, platform/standard")
    assert "cache_control" in json.dumps(with_prompt_cache(_body("platform/standard", "q")))
    assert anthropic_family("platform/standard", aliases=[]) is False


@pytest.mark.parametrize(
    "model", [CLAUDE, "bedrock/anthropic.claude-3", "vertex_ai/claude-haiku-4-5", "claude-opus-5"]
)
def test_anthropic_family_names(model: str) -> None:
    assert anthropic_family(model, aliases=[])


def test_the_callers_body_is_not_modified_and_a_second_pass_adds_nothing() -> None:
    original = _body(CLAUDE, "q")
    snapshot = copy.deepcopy(original)
    once = with_prompt_cache(original)
    assert original == snapshot
    assert with_prompt_cache(once) == once


def test_never_more_than_four_breakpoints() -> None:
    body = _body(CLAUDE, "q")
    marked = [{"type": "text", "text": f"t{i}", "cache_control": EPHEMERAL} for i in range(4)]
    body["messages"].insert(1, {"role": "assistant", "content": marked})
    assert json.dumps(with_prompt_cache(body)).count("cache_control") == MAX_BREAKPOINTS


def test_a_later_system_message_is_volatile_and_not_marked() -> None:
    body = _body(CLAUDE, "q")
    body["messages"].append({"role": "system", "content": "citation rule for this turn"})
    assert with_prompt_cache(body)["messages"][-1]["content"] == "citation rule for this turn"


def test_the_prompt_loop_builds_its_body_with_the_breakpoints() -> None:
    tool = LoopTool(name="zeta", description="d", parameters={"type": "object"})
    messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "q"}]
    body = LoopRequest(model=CLAUDE, max_turns=2).body(messages, [tool])
    assert body["messages"][0]["content"][0]["cache_control"] == EPHEMERAL
    bare = LoopRequest(model=CLAUDE, max_turns=2).body(messages[1:], [tool])
    assert bare["tools"][-1]["cache_control"] == EPHEMERAL, "without a system block the last tool is marked"
    assert messages[0]["content"] == SYSTEM, "the loop's own history stays plain"
    plain = LoopRequest(model="openai/gpt-5", max_turns=2).body(messages, [tool])
    assert "cache_control" not in json.dumps(plain)


def test_cache_counters_read_both_spellings() -> None:
    anthropic = cache_counters({"cache_read_input_tokens": 90, "cache_creation_input_tokens": 10})
    assert anthropic == {"cache_read_tokens": 90, "cache_write_tokens": 10}
    assert cache_counters({"prompt_tokens_details": {"cached_tokens": 5}})["cache_read_tokens"] == 5
    assert cache_counters(None) == {"cache_read_tokens": 0, "cache_write_tokens": 0}


def _marked(text: str) -> dict[str, Any]:
    return {
        "role": "system",
        "content": [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}],
    }


def test_append_to_system_extends_a_string_as_ever() -> None:
    from tranibor_core.prompt_cache import append_to_system

    message = {"role": "system", "content": "Be brief."}
    assert append_to_system(message, "Rule.") == {"role": "system", "content": "Be brief.\n\nRule."}
    assert message["content"] == "Be brief.", "the message given is not changed"


def test_append_to_system_keeps_the_breakpoint_on_the_last_text_block() -> None:
    from tranibor_core.prompt_cache import append_to_system, content_text

    message = _marked("Be brief.")
    out = append_to_system(message, "Rule.")
    assert out["content"] == [
        {"type": "text", "text": "Be brief.\n\nRule.", "cache_control": {"type": "ephemeral"}}
    ]
    assert message["content"][0]["text"] == "Be brief.", "the message given is not changed"
    assert "[{'type'" not in content_text(out["content"])


def test_append_to_system_on_a_prepared_body_survives_a_second_pass() -> None:
    from tranibor_core.prompt_cache import append_to_system, with_prompt_cache

    body = with_prompt_cache(
        {
            "model": "claude-x",
            "messages": [{"role": "system", "content": "S"}, {"role": "user", "content": "q"}],
        }
    )
    body["messages"][0] = append_to_system(body["messages"][0], "R")
    again = with_prompt_cache(body)
    assert again["messages"][0]["content"] == [
        {"type": "text", "text": "S\n\nR", "cache_control": {"type": "ephemeral"}}
    ]


def test_append_to_system_adds_a_text_block_when_there_is_none() -> None:
    from tranibor_core.prompt_cache import append_to_system

    out = append_to_system({"role": "system", "content": []}, "R")
    assert out["content"] == [{"type": "text", "text": "R"}]


def test_content_text_reads_strings_and_blocks() -> None:
    from tranibor_core.prompt_cache import content_text

    assert content_text("a") == "a"
    assert (
        content_text([{"type": "text", "text": "a"}, {"type": "image_url"}, {"type": "text", "text": "b"}])
        == "a\n\nb"
    )
    assert content_text(None) == ""


# ───────────────────────────── tiers (S63-128 part 2, ADR 0283) ─────────────────────────────


def _tiered(*named: tuple[str, int]) -> tuple[dict[str, Any], dict[str, int]]:
    body = _body(CLAUDE, "q")
    body["tools"] = [_tool(name) for name, _ in named]
    return body, dict(named)


def _names(body: dict[str, Any]) -> list[str]:
    return [t["function"]["name"] for t in body["tools"]]


def _marked_tools(body: dict[str, Any]) -> list[str]:
    return [t["function"]["name"] for t in body["tools"] if "cache_control" in t]


def test_tools_are_sorted_by_tier_then_name_with_a_breakpoint_at_the_end_of_tier_zero() -> None:
    body, tiers = _tiered(("web_search", 2), ("memory", 1), ("insights__b", 0), ("draft_decision", 2))
    body["tools"].append(_tool("ada__a"))
    tiers["ada__a"] = 0
    prepared = with_prompt_cache(body, tiers=tiers)
    assert _names(prepared) == ["ada__a", "insights__b", "memory", "draft_decision", "web_search"]
    assert _marked_tools(prepared) == ["insights__b", "memory"], "the end of tier 0 and of tier 1"


def test_a_change_in_the_last_tier_leaves_the_cached_prefix_byte_identical() -> None:
    stable = [("ada__a", 0), ("insights__b", 0), ("memory", 1)]
    one, tiers_one = _tiered(*stable, ("draft_decision", 2))
    other, tiers_other = _tiered(*stable, ("web_fetch", 2), ("web_search", 2))
    first = with_prompt_cache(one, tiers=tiers_one)
    second = with_prompt_cache(other, tiers=tiers_other)
    k = _names(first).index("memory")
    assert json.dumps(first["tools"][: k + 1]) == json.dumps(second["tools"][: k + 1])
    assert _names(first)[k + 1] == "draft_decision" and _names(second)[k + 1] == "web_fetch"
    untiered = with_prompt_cache(one)
    assert _names(untiered) != _names(first), "sorted by name alone, draft_decision sits among the stable"


def test_the_end_of_tier_zero_moves_with_nothing_when_the_tools_change_after_it() -> None:
    body, tiers = _tiered(("a", 0), ("b", 0), ("c", 1))
    without_system = {**body, "messages": body["messages"][1:]}
    prepared = with_prompt_cache(without_system, tiers=tiers)
    assert _marked_tools(prepared) == ["b", "c"], "no system block: the last tool is marked too"


def test_a_breakpoint_never_repeats_the_system_block_on_the_last_tool() -> None:
    body, tiers = _tiered(("a", 0), ("b", 1))
    prepared = with_prompt_cache(body, tiers=tiers)
    assert _marked_tools(prepared) == ["a"], "tier 1 ends on the last tool: the system mark covers it"


def test_tiers_and_history_use_the_four_breakpoints_and_never_more() -> None:
    body, tiers = _tiered(("a", 0), ("b", 1), ("c", 2))
    body["messages"].insert(1, {"role": "assistant", "content": "earlier"})
    prepared = with_prompt_cache(body, tiers=tiers, cache_history=True)
    assert json.dumps(prepared).count("cache_control") == MAX_BREAKPOINTS
    assert _marked_tools(prepared) == ["a", "b"]
    for already in range(1, 5):  # whatever the caller had marked, the budget holds
        crowded = copy.deepcopy(body)
        blocks = [{"type": "text", "text": f"t{i}", "cache_control": EPHEMERAL} for i in range(already)]
        crowded["messages"].insert(1, {"role": "assistant", "content": blocks})
        again = with_prompt_cache(crowded, tiers=tiers, cache_history=True)
        assert json.dumps(again).count("cache_control") <= max(MAX_BREAKPOINTS, already)


def test_the_history_breakpoint_is_opt_in_and_marks_the_last_message() -> None:
    tool = LoopTool(name="a", description="d", parameters={"type": "object"})
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "answer"},
        {"role": "user", "content": "second"},
    ]
    off = LoopRequest(model=CLAUDE, max_turns=2).body(messages, [tool])
    assert off["messages"][-1]["content"] == "second", "a one-shot call pays no cache write for it"
    on = LoopRequest(model=CLAUDE, max_turns=2, cache_history=True).body(messages, [tool])
    assert on["messages"][-1]["content"] == [{"type": "text", "text": "second", "cache_control": EPHEMERAL}]
    assert on["messages"][-2]["content"] == "answer", "only the last one"
    assert messages[-1]["content"] == "second", "the loop's own history stays plain"
    openai = LoopRequest(model="openai/gpt-5", max_turns=2, cache_history=True).body(messages, [tool])
    assert "cache_control" not in json.dumps(openai)


def test_the_loop_orders_its_tools_by_tier() -> None:
    tools = [
        LoopTool("web_search", "d", {"type": "object"}, tier=2),
        LoopTool("zeta", "d", {"type": "object"}),
        LoopTool("memory", "d", {"type": "object"}, tier=1),
    ]
    body = LoopRequest(model=CLAUDE, max_turns=2).body([{"role": "user", "content": "q"}], tools)
    assert _names(body) == ["zeta", "memory", "web_search"]
    assert _marked_tools(body) == ["zeta", "memory"]
