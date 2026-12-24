"""What the guard decides about a request's fallback lists and its `extra_body` (ADR 0084, ADR 0350).

Which model answers when a call fails is the gateway's configuration: a request's own lists are removed for
every model and every key. `extra_body` becomes part of the provider's request, so it is masked like the rest.
"""

from __future__ import annotations

import copy
import json
import sys
from types import SimpleNamespace
from typing import Any

import pytest
from tranibor_core import llm_guardrail
from tranibor_core.llm_guardrail import (
    DIRECT_CALL_TYPES,
    FALLBACK_FIELDS,
    GUARD_METADATA_KEY,
    GUARD_REDACT,
    PII_METADATA_KEY,
    REDACTED,
    UPSTREAM_FIELDS,
    guard_response,
)

# The guard's class carries the former product name (ADR 0226): found by its suffix, not written again.
Guard: Any = next(
    v for k, v in vars(llm_guardrail).items() if k.endswith("Guardrail") and isinstance(v, type)
)
# Assembled at run time: gitleaks reads every branch.
SECRET = "AKIA" + "Q" * 16
THINKING = {"type": "thinking", "thinking": SECRET, "signature": "s"}
PLAIN = {"type": "thinking", "thinking": "plain"}
MODELS = ["platform/standard", "openrouter/acme/fast", "openrouter-zdr/acme/fast"]
MARKED = {GUARD_METADATA_KEY: GUARD_REDACT}


class _Key:
    def __init__(self, metadata: dict[str, Any] | None) -> None:
        self.metadata = metadata


async def hook(data: dict[str, Any], metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    guard = Guard(guardrail_name="secrets", event_hook="pre_call", default_on=True)
    result: dict[str, Any] = await guard.async_pre_call_hook(_Key(metadata), None, data, "acompletion")
    return result


def body(model: str, **more: Any) -> dict[str, Any]:
    return {"model": model, "messages": [{"role": "user", "content": "hello"}], **more}


@pytest.mark.parametrize("metadata", [None, {}, MARKED, {PII_METADATA_KEY: "mask:email"}])
@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("field", FALLBACK_FIELDS)
async def test_a_requests_fallback_list_is_removed(
    field: str, model: str, metadata: dict[str, Any] | None
) -> None:
    plain = await hook(body(model), metadata)
    assert await hook(body(model, **{field: ["other/model"]}), metadata) == plain


async def test_the_lists_of_a_settings_override_are_removed_and_its_other_settings_stay() -> None:
    """On a provider route the whole override goes (`test_llm_guard_provider_routing.py`)."""
    model = MODELS[0]
    override = {"num_retries": 2, **{field: [{model: ["other/model"]}] for field in FALLBACK_FIELDS}}
    before = copy.deepcopy(override)
    out = await hook(body(model, router_settings_override=override))
    assert out["router_settings_override"] == {"num_retries": 2}
    assert override == before  # the gateway may hold this very object in its cache


async def test_an_override_with_nothing_to_remove_is_left_as_it_is() -> None:
    override = {"num_retries": 2}
    out = await hook(body(MODELS[0], router_settings_override=override))
    assert out["router_settings_override"] is override


@pytest.mark.parametrize("override", ["text", ["fallbacks"], 3])
async def test_an_override_that_is_not_an_object_is_removed(override: Any) -> None:
    assert "router_settings_override" not in await hook(body(MODELS[0], router_settings_override=override))


async def test_a_marked_keys_extra_body_is_masked() -> None:
    extra = {"messages": [{"role": "user", "content": f"key {SECRET}"}], "top_k": 5}
    out = await hook(body(MODELS[0], extra_body=extra), MARKED)
    assert SECRET not in str(out)
    assert REDACTED in out["extra_body"]["messages"][0]["content"]
    assert out["extra_body"]["top_k"] == 5


async def test_personal_data_in_extra_body_stops_a_blocked_keys_request() -> None:
    extra = {"messages": [{"role": "user", "content": "write to jane.doe@example.com"}]}
    with pytest.raises(ValueError, match="personal data"):
        await hook(body(MODELS[0], extra_body=extra), {PII_METADATA_KEY: "block:email"})


async def test_an_unmarked_keys_extra_body_is_untouched() -> None:
    extra = {"messages": [{"role": "user", "content": f"key {SECRET}"}]}
    out = await hook(body(MODELS[0], extra_body=copy.deepcopy(extra)))
    assert out["extra_body"] == extra


SCOPED = {
    "custom_llm_provider": "anthropic",
    "extra_headers": {"anthropic-beta": "b", "anthropic-version": "v"},
}


@pytest.mark.parametrize("metadata", [None, MARKED])
@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("field", ["extra_headers", "headers", "provider_specific_header"])
@pytest.mark.parametrize("name", ["authorization", "X-Api-Key", "x-other"])
async def test_a_request_sets_no_header_of_the_providers_request(
    name: str, field: str, model: str, metadata: dict[str, Any] | None
) -> None:
    value: dict[str, Any] = {name: "v"}
    if field == "provider_specific_header":
        value = {"custom_llm_provider": "openai,anthropic", "extra_headers": value}
    plain = await hook(body(model), metadata)
    assert await hook(body(model, **{field: value}), metadata) == plain


@pytest.mark.parametrize("metadata", [None, MARKED])
@pytest.mark.parametrize("model", MODELS)
async def test_a_request_sets_no_key_of_the_provider(model: str, metadata: dict[str, Any] | None) -> None:
    assert await hook(body(model, api_key="v"), metadata) == await hook(body(model), metadata)


@pytest.mark.parametrize("metadata", [None, MARKED])
@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("field", UPSTREAM_FIELDS)
async def test_a_request_does_not_choose_the_provider_nor_its_account(
    field: str, model: str, metadata: dict[str, Any] | None
) -> None:
    assert await hook(body(model, **{field: "other"}), metadata) == await hook(body(model), metadata)


async def test_every_parameter_of_a_deployment_is_removed_from_a_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LiteLLM is not installed here: the class is stood in for, and the live suite reads the real one."""
    fields = dict.fromkeys(["model", "timeout", "vector_store_id", "region_name", "a_new_parameter"])
    module = SimpleNamespace(LiteLLM_Params=SimpleNamespace(model_fields=fields))
    with monkeypatch.context() as inside:
        inside.setattr(llm_guardrail, "_Base", type("Base", (), {}))
        inside.setitem(sys.modules, "litellm.types.router", module)
        found = llm_guardrail._deployment_fields()
    assert found == {"region_name", "a_new_parameter"}
    monkeypatch.setattr(llm_guardrail, "_DEPLOYMENT_FIELDS", found)
    out = await hook(body(MODELS[0], region_name="x", a_new_parameter=1, timeout=3))
    assert out == body(MODELS[0], timeout=3)


@pytest.mark.parametrize("metadata", [None, MARKED])
@pytest.mark.parametrize("call_type", sorted(DIRECT_CALL_TYPES))
async def test_a_direct_route_to_a_provider_is_refused(
    call_type: str, metadata: dict[str, Any] | None
) -> None:
    guard = Guard(guardrail_name="secrets", event_hook="pre_call", default_on=True)
    with pytest.raises(ValueError, match="direct routes"):
        await guard.async_pre_call_hook(_Key(metadata), None, body(MODELS[0]), call_type)


def _reasoning(content: str) -> dict[str, Any]:
    return {"type": "reasoning", "id": "rs_1", "encrypted_content": content}


@pytest.mark.parametrize("shape", ["dict", "object"])
@pytest.mark.parametrize(
    "content",
    [json.dumps([THINKING]), f"[not json {SECRET}"],
)
def test_encrypted_content_that_shows_a_secret_in_the_clear_is_removed(content: str, shape: str) -> None:
    """What LiteLLM writes there for an Anthropic model on `/v1/responses` is plain JSON."""
    item: Any = _reasoning(content)
    answer: Any = {"output": [item]} if shape == "dict" else SimpleNamespace(output=[SimpleNamespace(**item)])
    assert guard_response(answer) == 1
    assert SECRET not in str(answer)


@pytest.mark.parametrize("content", ["gAAAA" + SECRET, json.dumps([PLAIN])])
def test_encrypted_content_stays_when_it_is_opaque_or_shows_no_secret(content: str) -> None:
    answer = {"output": [_reasoning(content)]}
    assert guard_response(answer) == 0
    assert answer == {"output": [_reasoning(content)]}


async def test_the_version_and_betas_an_engine_asks_of_anthropic_stay() -> None:
    assert (await hook(body(MODELS[0], provider_specific_header=copy.deepcopy(SCOPED)))) == body(
        MODELS[0], provider_specific_header=SCOPED
    )
    mixed = {**SCOPED, "extra_headers": {**SCOPED["extra_headers"], "Authorization": "x"}}  # type: ignore[dict-item]
    out = await hook(body(MODELS[0], provider_specific_header=[mixed, {"extra_headers": {"x-api-key": "x"}}]))
    assert out["provider_specific_header"] == [SCOPED]


@pytest.mark.parametrize("given", ["text", 3, None, {}, [], [None], {"extra_headers": "text"}])
async def test_a_malformed_scoped_header_is_removed(given: Any) -> None:
    assert await hook(body(MODELS[0], provider_specific_header=given)) == body(MODELS[0])


def _routes(monkeypatch: pytest.MonkeyPatch) -> Any:
    """LiteLLM's route check, stood in for: it allows everything and says what it was asked."""

    class RouteChecks:
        @staticmethod
        def should_call_route(route: str, valid_token: Any, request: Any = None) -> str:
            return route

    monkeypatch.setattr(llm_guardrail, "_Base", type("Base", (), {}))
    monkeypatch.setitem(
        sys.modules, "litellm.proxy.auth.route_checks", SimpleNamespace(RouteChecks=RouteChecks)
    )
    http = type("HTTPException", (Exception,), {"__init__": lambda self, **said: self.__dict__.update(said)})
    monkeypatch.setitem(sys.modules, "fastapi", SimpleNamespace(HTTPException=http))
    llm_guardrail.refuse_unguarded_counts()
    wrapped = RouteChecks.should_call_route
    llm_guardrail.refuse_unguarded_counts()
    assert RouteChecks.should_call_route is wrapped, "a reloaded configuration wraps it once"
    return RouteChecks


COUNTS = [
    "/v1/messages/count_tokens",
    "/v1beta/models/platform/standard:countTokens",
    "/v1/responses/input_tokens",
    "/responses/input_tokens/",
]


@pytest.mark.parametrize("metadata", [MARKED, {PII_METADATA_KEY: "mask:email"}])
@pytest.mark.parametrize("route", COUNTS)
def test_a_token_count_is_refused_to_a_key_that_is_masked(
    monkeypatch: pytest.MonkeyPatch, route: str, metadata: dict[str, Any]
) -> None:
    checks = _routes(monkeypatch)
    with pytest.raises(Exception) as refused:
        checks.should_call_route(route=route, valid_token=_Key(metadata), request=None)
    assert vars(refused.value)["status_code"] == 403


@pytest.mark.parametrize("route", [*COUNTS, "/v1/messages", "/v1/responses"])
def test_the_other_routes_and_keys_are_litellm_s_to_decide(
    monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    checks = _routes(monkeypatch)
    assert checks.should_call_route(route, _Key(None)) == route
    if route not in COUNTS:
        assert checks.should_call_route(route, _Key(MARKED)) == route
