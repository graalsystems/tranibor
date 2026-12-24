"""The guard decides the aggregator's routing, never the caller (S106-21, ADR 0350).

On `openrouter-zdr/…` the demand to reach only endpoints that keep nothing is forced into `extra_body` (the
spike showed that is where it wins) and whatever the client sent as `provider` is deleted; on `openrouter/…`
the client's `provider` is removed. This holds whatever the key's metadata says: it is not a per-run option.
"""

from __future__ import annotations

import copy
import json
import logging
import pathlib
from typing import Any

import pytest
from tranibor_core import llm_guardrail
from tranibor_core.llm_guardrail import (
    GUARD_METADATA_KEY,
    GUARD_REDACT,
    PII_METADATA_KEY,
    ROUTE_PLAIN,
    ROUTE_ZERO_RETENTION,
    ZERO_RETENTION_CALL_TYPES,
    ZERO_RETENTION_ROUTING,
    pin_provider_routing,
)
from tranibor_core.provider_routes import PROVIDER_ROUTE_PREFIXES, is_under_route_prefix

FORCED = {"zdr": True, "data_collection": "deny"}
WIDER = {"order": ["evil"], "zdr": False, "data_collection": "allow", "allow_fallbacks": True}
ZDR = "openrouter-zdr/acme/fast"
PLAIN = "openrouter/acme/fast"


# The guard's class carries the former product name (ADR 0226): found by its suffix, not written again.
Guard: Any = next(
    v for k, v in vars(llm_guardrail).items() if k.endswith("Guardrail") and isinstance(v, type)
)


class _Key:
    def __init__(self, metadata: dict[str, Any] | None) -> None:
        self.metadata = metadata


async def hook(
    data: dict[str, Any], metadata: dict[str, Any] | None = None, call_type: str = "acompletion"
) -> dict[str, Any]:
    guard = Guard(guardrail_name="secrets", event_hook="pre_call", default_on=True)
    result: dict[str, Any] = await guard.async_pre_call_hook(_Key(metadata), None, data, call_type)
    return result


def body(model: str, **more: Any) -> dict[str, Any]:
    return {"model": model, "messages": [{"role": "user", "content": "hello"}], **more}


KEYS = [None, {}, {GUARD_METADATA_KEY: GUARD_REDACT}, {PII_METADATA_KEY: "mask:email"}]


@pytest.mark.parametrize("metadata", KEYS)
async def test_the_zero_retention_route_forces_the_demand_whatever_the_keys_metadata_says(
    metadata: dict[str, Any] | None,
) -> None:
    out = await hook(body(ZDR), metadata)
    assert out["extra_body"] == {"provider": FORCED} and "provider" not in out


@pytest.mark.parametrize("stream", [False, True])
async def test_a_streamed_request_gets_the_same_demand(stream: bool) -> None:
    out = await hook(body(ZDR, stream=stream, stream_options={"include_usage": True}))
    assert out["extra_body"]["provider"] == FORCED and out["stream"] is stream


async def test_a_client_provider_at_the_top_level_is_deleted_and_the_demand_forced() -> None:
    out = await hook(body(ZDR, provider=WIDER))
    assert "provider" not in out and out["extra_body"] == {"provider": FORCED}


async def test_a_client_provider_in_extra_body_is_replaced() -> None:
    out = await hook(body(ZDR, extra_body={"provider": WIDER, "reasoning": {"effort": "low"}}))
    assert out["extra_body"] == {"reasoning": {"effort": "low"}, "provider": FORCED}


async def test_both_client_spots_at_once() -> None:
    out = await hook(body(ZDR, provider=WIDER, extra_body={"provider": {"order": ["x"]}}))
    assert "provider" not in out and out["extra_body"] == {"provider": FORCED}


@pytest.mark.parametrize("extra", ["a string", 3, ["provider"], None, True])
async def test_an_extra_body_that_is_not_an_object_is_replaced_never_forwarded(extra: Any) -> None:
    out = await hook(body(ZDR, extra_body=extra))
    assert out["extra_body"] == {"provider": FORCED}


async def test_the_forced_object_is_the_whole_object() -> None:
    out = await hook(body(ZDR, extra_body={"provider": {**WIDER, "only": ["x"], "ignore": ["y"]}}))
    assert out["extra_body"]["provider"] == {"zdr": True, "data_collection": "deny"}
    assert set(out["extra_body"]["provider"]) == {"zdr", "data_collection"}


async def test_the_forced_object_is_a_copy_a_request_cannot_edit() -> None:
    first = await hook(body(ZDR))
    first["extra_body"]["provider"]["zdr"] = False
    assert ZERO_RETENTION_ROUTING == FORCED
    assert (await hook(body(ZDR)))["extra_body"]["provider"] == FORCED


@pytest.mark.parametrize("spelling", [" openrouter-zdr/a/b", "OpenRouter-ZDR/a/b", "openrouter-zdr/a/b "])
async def test_a_spelling_the_gateway_may_still_route_is_pinned_too(spelling: str) -> None:
    out = await hook(body(spelling, provider=WIDER))
    assert out["extra_body"] == {"provider": FORCED} and "provider" not in out


@pytest.mark.parametrize("metadata", KEYS)
async def test_the_plain_route_loses_every_client_provider(metadata: dict[str, Any] | None) -> None:
    out = await hook(
        body(PLAIN, provider=WIDER, extra_body={"provider": WIDER, "usage": {"include": True}}), metadata
    )
    assert "provider" not in out and out["extra_body"] == {"usage": {"include": True}}


async def test_the_plain_route_with_only_one_spot() -> None:
    assert "provider" not in await hook(body(PLAIN, provider=WIDER))
    assert "extra_body" not in await hook(body(PLAIN, extra_body={"provider": WIDER}))


@pytest.mark.parametrize("extra", ["a string", 3, ["provider"], None])
async def test_a_plain_request_with_an_extra_body_that_is_not_an_object_loses_it(extra: Any) -> None:
    assert "extra_body" not in await hook(body(PLAIN, extra_body=extra))


async def test_a_plain_request_with_nothing_to_remove_is_left_as_it_is() -> None:
    request = body(PLAIN, temperature=0.2)
    assert await hook(copy.deepcopy(request)) == request


@pytest.mark.parametrize(
    "model", ["platform/standard", "anthropic/claude-sonnet-5", "openrouterx/a", "openrouter", None]
)
async def test_any_other_model_is_untouched_byte_for_byte(model: Any) -> None:
    request = body("x", provider=WIDER, extra_body={"provider": WIDER})
    request["model"] = model
    before = json.dumps(request, sort_keys=True, default=str)
    assert json.dumps(await hook(request), sort_keys=True, default=str) == before


async def test_a_marked_keys_request_is_still_masked_and_routed() -> None:
    token = "ghs_" + "x1" * 15
    out = await hook(
        body(ZDR, messages=[{"role": "user", "content": f"use {token}"}]), {GUARD_METADATA_KEY: GUARD_REDACT}
    )
    assert token not in json.dumps(out) and out["extra_body"]["provider"] == FORCED


def test_the_function_reports_what_it_did() -> None:
    assert pin_provider_routing(body(ZDR)) == "forced"
    assert pin_provider_routing(body(PLAIN)) == "removed"
    assert pin_provider_routing(body("platform/standard")) is None
    assert pin_provider_routing({"messages": []}) is None


def test_the_guards_prefixes_agree_with_the_route_table() -> None:
    """The guard is copied into the gateway image and imports nothing: its constants follow the table."""
    assert PROVIDER_ROUTE_PREFIXES["openrouter"] == (ROUTE_PLAIN, ROUTE_ZERO_RETENTION)
    assert is_under_route_prefix(f"{ROUTE_ZERO_RETENTION}/x") and is_under_route_prefix(f"{ROUTE_PLAIN}/x")


def test_the_chart_copy_is_the_guard_that_pins_routing() -> None:
    root = pathlib.Path(__file__).resolve().parents[3]
    (copy_,) = (root / "charts/tranibor/charts/litellm/files").glob("*_guardrail.py")
    assert copy_.read_bytes() == pathlib.Path(llm_guardrail.__file__).read_bytes()
    assert "pin_provider_routing(data, call)" in copy_.read_text(encoding="utf-8")


# ───────────── the caller chooses the model by its name only (S106-21) ─────────────

ROUTES = [ZDR, PLAIN]
SELECTORS: dict[str, Any] = {
    "models": ["other/model"],
    "route": "fallback",
    "preset": "@preset/mine",
    "plugins": [{"id": "web", "max_results": 5}],
    "transforms": ["middle-out"],
    "service_tier": "priority",
    "debug": {"echo_upstream_body": True},
    "trace": {"trace_id": "t"},
    "deferred_tools": {"profile": "universal"},
    "stop_server_tools_when": [{"type": "max_tool_calls"}],
    "fallbacks": [{"model": "other/model"}],
    "mcp_servers": [{"type": "url", "url": "https://example.com/mcp", "name": "m"}],
    "speed": "fast",
    "session_id": "s",
    "image_config": {"a": 1},
    "background": True,
    "access_programs": {"cyber": "standard"},
    "safeguards": [],
}


@pytest.mark.parametrize("model", ROUTES)
@pytest.mark.parametrize("field", sorted(SELECTORS))
async def test_a_field_that_picks_a_model_a_route_or_a_plugin_does_not_reach_the_provider(
    model: str, field: str
) -> None:
    top = await hook(body(model, **{field: SELECTORS[field]}))
    assert field not in top
    nested = await hook(body(model, extra_body={field: SELECTORS[field]}))
    assert field not in nested.get("extra_body", {})


@pytest.mark.parametrize("model", ROUTES)
async def test_every_selector_at_once_leaves_only_the_answer_shaping_fields(model: str) -> None:
    keep = {"temperature": 0.2, "max_tokens": 9, "stream": True, "stream_options": {"include_usage": True}}
    out = await hook(body(model, **keep, **SELECTORS, extra_body=dict(SELECTORS)))
    assert not set(SELECTORS) & set(out)
    assert {k: out[k] for k in keep} == keep
    assert set(out.get("extra_body", {})) <= {"provider"}


@pytest.mark.parametrize("model", ROUTES)
async def test_an_allowed_extra_body_key_survives_and_an_unknown_one_is_dropped(model: str) -> None:
    sent = {
        "reasoning": {"effort": "high"},
        "usage": {"include": True},
        "cache_control": {"type": "ephemeral"},
    }
    out = await hook(body(model, extra_body={**sent, "future_routing_field": {"x": 1}, "anything": 1}))
    kept = {k: v for k, v in out["extra_body"].items() if k != "provider"}
    assert kept == sent
    assert set(sent) == set(llm_guardrail.EXTRA_BODY_ALLOWED)


async def test_the_answer_shaping_fields_stay() -> None:
    request = body(PLAIN, temperature=0.1, tools=[{"type": "function", "function": {"name": "f"}}])
    assert await hook(copy.deepcopy(request)) == request


@pytest.mark.parametrize("model", ROUTES)
async def test_a_server_tool_is_removed_and_a_function_tool_stays(model: str) -> None:
    fn = {"type": "function", "function": {"name": "f"}}
    out = await hook(body(model, tools=[fn, {"type": "openrouter:web_search"}], tool_choice="auto"))
    assert out["tools"] == [fn] and out["tool_choice"] == "auto"
    only = await hook(body(model, tools=[{"type": "OpenRouter:fusion"}], tool_choice="auto"))
    assert "tools" not in only and "tool_choice" not in only


@pytest.mark.parametrize("model", ROUTES)
@pytest.mark.parametrize("suffix", ["online", "nitro", "floor", "ONLINE"])
async def test_a_routing_suffix_on_the_model_name_is_refused(model: str, suffix: str) -> None:
    with pytest.raises(ValueError, match="routing suffix"):
        await hook(body(f"{model}:{suffix}"))


async def test_a_real_variant_suffix_is_not_a_routing_suffix() -> None:
    for suffix in ("free", "thinking", "extended"):
        assert (await hook(body(f"{PLAIN}:{suffix}")))["model"] == f"{PLAIN}:{suffix}"


async def test_another_model_keeps_every_selector_byte_for_byte() -> None:
    top = {k: v for k, v in SELECTORS.items() if k not in llm_guardrail.FALLBACK_FIELDS}  # every model's
    request = body("platform/standard", tools=[{"type": "openrouter:web_search"}], **top)
    request["extra_body"] = {**SELECTORS, "anything": 1}
    before = json.dumps(request, sort_keys=True)
    assert json.dumps(await hook(request), sort_keys=True) == before


# ───────────── the top level of a provider-route request is an allowlist (#3592) ─────────────

#: The keys of the data LiteLLM 1.108.12 handed to the hook for each engine, recorded on 2026-12-23
#: (codex-acp 0.16.0, goose 1.9.0, opencode 1.18.31, the runner image's, through the chart's guard).
RECORDED = {
    "codex /v1/responses": (
        "client_metadata drop_params include input instructions litellm_call_id litellm_logging_obj "
        "litellm_metadata litellm_session_id litellm_trace_id model parallel_tool_calls prompt_cache_key "
        "proxy_server_request reasoning secret_fields store stream tool_choice tools"
    ),
    "goose /v1/chat/completions": (
        "litellm_call_id litellm_logging_obj messages metadata model proxy_server_request reasoning_effort "
        "secret_fields stream stream_options tools"
    ),
    "opencode /chat/completions": (
        "litellm_call_id litellm_logging_obj litellm_session_id litellm_trace_id max_tokens messages "
        "metadata model proxy_server_request reasoning_effort secret_fields stream stream_options "
        "tool_choice tools"
    ),
}


@pytest.mark.parametrize("model", ROUTES)
@pytest.mark.parametrize("engine", sorted(RECORDED))
async def test_nothing_an_engine_or_the_gateway_puts_in_a_request_is_removed(model: str, engine: str) -> None:
    keys = RECORDED[engine].split()
    out = await hook({key: model if key == "model" else f"v-{key}" for key in keys if key != "tools"})
    assert set(out) - {"extra_body"} == set(keys) - {"tools"}


@pytest.mark.parametrize("model", ROUTES)
async def test_a_field_nobody_listed_is_removed_and_its_name_only_is_logged(
    model: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=llm_guardrail._logger.name):
        out = await hook(body(model, tomorrows_model_picker={"model": "secret-value"}))
    assert "tomorrows_model_picker" not in out
    assert "tomorrows_model_picker" in caplog.text and "secret-value" not in caplog.text


async def test_a_removed_name_that_is_not_a_plain_identifier_is_not_written(
    caplog: pytest.LogCaptureFixture,
) -> None:
    token = "ghs_" + "x1" * 15
    with caplog.at_level(logging.INFO, logger=llm_guardrail._logger.name):
        out = await hook(body(PLAIN, **{token: 1, "a line\nforged": 1}))
    assert set(out) == {"model", "messages"}
    assert "<unnamed>" in caplog.text and token not in caplog.text and "forged" not in caplog.text


@pytest.mark.parametrize("model", ROUTES)
async def test_the_gateways_own_routing_fields_are_removed(model: str) -> None:
    lists: dict[str, Any] = {field: ["other/model"] for field in llm_guardrail.FALLBACK_FIELDS}
    out = await hook(body(model, **lists, router_settings_override={"num_retries": 2, **lists}))
    assert set(out) - {"extra_body"} == {"model", "messages"}


@pytest.mark.parametrize("model", ROUTES)
async def test_a_text_prompt_stays_and_a_stored_prompt_template_goes(model: str) -> None:
    assert (await hook({"model": model, "prompt": "say hi"}))["prompt"] == "say hi"
    assert "prompt" not in await hook({"model": model, "prompt": {"id": "pmpt_1"}})


def test_a_field_is_decided_one_way_only() -> None:
    allowed = llm_guardrail.PROVIDER_REQUEST_FIELDS
    assert not allowed & set(llm_guardrail.ROUTING_FIELDS)
    assert not llm_guardrail.GATEWAY_REQUEST_FIELDS & set(llm_guardrail.ROUTING_FIELDS)
    assert set(SELECTORS) | {"provider"} == set(llm_guardrail.ROUTING_FIELDS)


DECISION = {"state": {"title": "hello"}, "questions": {"urgent": {"type": "noul", "instructions": "Today?"}}}


@pytest.mark.parametrize("model", [PLAIN, "platform/decide"])
async def test_a_decision_keeps_what_it_asks(model: str) -> None:
    asked = {"model": model, **DECISION}
    assert (
        await hook({**asked, **({"provider": WIDER} if model == PLAIN else {})}, None, "asystemone") == asked
    )


async def test_a_decision_s_fields_are_no_other_call_s() -> None:
    assert await hook(body(PLAIN, **DECISION)) == body(PLAIN)


async def test_a_decision_s_state_is_read_for_what_the_key_masks() -> None:
    asked = {"model": PLAIN, "state": {"title": "write to a@b.fr"}, "questions": DECISION["questions"]}
    out = await hook(asked, {PII_METADATA_KEY: "mask:email"}, "asystemone")
    assert "a@b.fr" not in json.dumps(out) and out["questions"] == DECISION["questions"]


@pytest.mark.parametrize(
    "call_type", ["asystemone", "agenerate_content", "adecisions", "acreate_batch", "tomorrows_call", None]
)
async def test_a_call_that_cannot_carry_the_demand_is_refused_on_the_zero_retention_route(
    call_type: Any,
) -> None:
    with pytest.raises(ValueError, match="zero retention"):
        await hook({"model": ZDR, **DECISION}, None, call_type)


@pytest.mark.parametrize("call_type", sorted(ZERO_RETENTION_CALL_TYPES))
async def test_a_call_that_carries_the_demand_is_served(call_type: str) -> None:
    assert (await hook(body(ZDR), None, call_type))["extra_body"] == {"provider": FORCED}


GEMINI = {
    "contents": [{"role": "user", "parts": [{"text": "hello"}]}],
    "systemInstruction": {"parts": [{"text": "be brief"}]},
    "generationConfig": {"maxOutputTokens": 9},
}


@pytest.mark.parametrize("call_type", ["agenerate_content", "agenerate_content_stream"])
async def test_a_gemini_request_keeps_its_own_fields(call_type: str) -> None:
    asked = {"model": PLAIN, **GEMINI, "_litellm_raw_sse_stream": True}
    assert await hook({**asked, "provider": WIDER, "cachedContent": "x"}, None, call_type) == asked
    assert await hook(body(PLAIN, **GEMINI)) == body(PLAIN)
