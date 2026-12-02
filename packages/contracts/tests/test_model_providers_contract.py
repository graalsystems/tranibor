# SPDX-License-Identifier: Apache-2.0
"""ADR 0258: several model providers per level, in the contract (S91-11).

The contract declares a provider resource (kind, name, base URL, level, a sealed key's state), the routes at
the platform and organisation levels, and the provider a model names. Nothing here serves a route: that is
S91-17.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator
from tranibor_contracts import ModelRef

KINDS = ("litellm", "openai-compatible", "openrouter", "direct")
LEVELS = ("platform", "organisation")
VERBS = ("get", "post", "put", "patch", "delete")


def _spec() -> dict[str, Any]:
    return contracts.load_openapi()


def _validator(name: str) -> Draft202012Validator:
    """A validator for one component schema, `$ref`s resolved against the document."""
    return Draft202012Validator({"$ref": f"#/components/schemas/{name}", "components": _spec()["components"]})


def _errors(name: str, document: Any) -> list[str]:
    return [e.message for e in _validator(name).iter_errors(document)]


def _operations(prefix: str) -> dict[str, str]:
    """`{operationId: "VERB path"}` of the provider routes under a prefix."""
    return {
        op["operationId"]: f"{verb.upper()} {path}"
        for path, item in _spec()["paths"].items()
        if path.startswith(prefix)
        for verb, op in item.items()
        if verb in VERBS
    }


def test_the_kinds_and_levels_are_the_adr_s() -> None:
    schemas = _spec()["components"]["schemas"]
    assert tuple(schemas["ModelProviderKind"]["enum"]) == KINDS
    assert tuple(schemas["ModelProviderLevel"]["enum"]) == LEVELS


@pytest.mark.parametrize("kind", KINDS)
def test_a_provider_of_each_kind_validates(kind: str) -> None:
    body: dict[str, Any] = {"name": f"my-{kind}"[:39], "kind": kind}
    if kind != "openrouter":
        body["base_url"] = "https://gateway.example.com/v1"
    assert _errors("ModelProviderCreate", body) == []


def test_an_unknown_kind_is_refused() -> None:
    assert _errors("ModelProviderCreate", {"name": "acme", "kind": "bedrock"})


@pytest.mark.parametrize("name", ["", "A", "x", "1abc", "has space", "under_score", "a" * 41])
def test_a_provider_name_is_a_slug(name: str) -> None:
    assert _errors("ModelProviderCreate", {"name": name, "kind": "openrouter"})


def test_a_provider_is_created_without_a_key() -> None:
    schema = _spec()["components"]["schemas"]["ModelProviderCreate"]
    assert "key" not in schema["properties"] and "api_key" not in schema["properties"]
    assert not {"key", "api_key", "secret", "value"} & set(schema["properties"])


def test_a_provider_never_carries_a_key() -> None:
    """The write-only rule of ADR 0058, read from the contract: only a key's state comes back."""
    schemas = _spec()["components"]["schemas"]
    assert set(schemas["ModelProvider"]["properties"]) & {"api_key", "secret", "value", "token"} == set()
    assert set(schemas["ModelProviderKey"]["properties"]) == {"set", "set_at", "set_by"}
    assert schemas["SecretValue"]["properties"]["value"]["writeOnly"] is True
    for path in ("/orgs/{org}/providers/{name}/key", "/platform/providers/{name}/key"):
        put = _spec()["paths"][path]["put"]
        body = put["requestBody"]["content"]["application/json"]["schema"]
        assert body == {"$ref": "#/components/schemas/SecretValue"}


def test_a_provider_answer_validates() -> None:
    answer = {
        "name": "openrouter",
        "kind": "openrouter",
        "level": "organisation",
        "base_url": None,
        "enabled": True,
        "status": "ok",
        "key": {"set": True, "set_at": "2026-12-02T10:00:00Z", "set_by": "admin@example.com"},
        "capabilities": ["list_models", "virtual_keys", "hard_budget", "spend_readback", "pricing"],
    }
    assert _errors("ModelProvider", answer) == []
    assert _errors("ModelProvider", {**answer, "level": "tenant"})
    assert _errors("ModelProvider", {k: v for k, v in answer.items() if k != "key"})


def test_two_providers_in_one_organisation_fit_one_page() -> None:
    row = {
        "kind": "litellm",
        "level": "organisation",
        "enabled": True,
        "status": "untested",
        "key": {"set": False},
        "capabilities": [],
    }
    page = {
        "items": [{**row, "name": "litellm-eu"}, {**row, "name": "litellm-us"}],
        "meta": {"next_cursor": None, "has_more": False},
    }
    assert _errors("ModelProviderPage", page) == []


def test_the_routes_exist_at_both_levels() -> None:
    org = _operations("/orgs/{org}/providers")
    platform = _operations("/platform/providers")
    assert sorted(op.replace("Org", "", 1) for op in org) == sorted(
        op.replace("Platform", "", 1) for op in platform
    )
    assert len(org) == 8
    assert set(org.values()) >= {
        "POST /orgs/{org}/providers",
        "GET /orgs/{org}/providers",
        "PUT /orgs/{org}/providers/{name}/key",
        "DELETE /orgs/{org}/providers/{name}/key",
        "POST /orgs/{org}/providers/{name}/test",
    }


def test_a_second_provider_has_no_one_gateway_conflict() -> None:
    """ADR 0109's `409` for a second gateway is gone: left are a taken name, `direct`, a host, a use."""
    codes = _spec()["components"]["schemas"]["ModelProviderConflict"]["properties"]["code"]["enum"]
    assert codes == ["provider_name_taken", "direct_refused", "provider_in_use"]
    create = _spec()["paths"]["/orgs/{org}/providers"]["post"]
    assert "no one-gateway conflict" in create["description"]


def test_a_model_names_its_provider() -> None:
    schemas = _spec()["components"]["schemas"]
    for name in ("GatewayModel", "ModelCatalogueEntry", "ModelCatalogueEntryCreate", "UsableModel"):
        assert schemas[name]["properties"]["provider_name"]["type"] == ["string", "null"], name
    # The vendor stays beside it: the marks of ADR 0259 draw the vendor, this names the route.
    assert "provider" in schemas["GatewayModel"]["properties"]


def test_a_run_records_its_provider() -> None:
    assert ModelRef(litellm_model="m", base_url="http://gw").provider_name is None
    assert (
        ModelRef(litellm_model="m", base_url="http://gw", provider_name="openrouter").provider_name
        == "openrouter"
    )
    schema = contracts.load_schema("stage-input.schema.json")
    ref = next(d for d in _walk(schema) if d.get("properties", {}).get("litellm_model"))
    assert "provider_name" in ref["properties"]


def _walk(node: Any) -> Any:
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def test_the_schema_file_is_json() -> None:
    json.dumps(contracts.load_schema("stage-input.schema.json"))
