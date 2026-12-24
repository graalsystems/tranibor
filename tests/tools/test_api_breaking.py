# SPDX-License-Identifier: Apache-2.0
"""What `tools/api_breaking.py` calls a break, and what it lets through."""

from __future__ import annotations

import copy
import importlib.util
import json
import pathlib
from typing import Any

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("api_breaking", ROOT / "tools" / "api_breaking.py")
assert _spec is not None and _spec.loader is not None
ab = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ab)

BASE: dict[str, Any] = {
    "openapi": "3.1.0",
    "paths": {
        "/things/{id}": {
            "parameters": [{"in": "path", "name": "id", "required": True, "schema": {"type": "string"}}],
            "get": {
                "parameters": [{"in": "query", "name": "q", "schema": {"type": "string"}}],
                "responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/c/Thing"}}}}},
            },
            "post": {
                "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/c/New"}}}},
                "responses": {"201": {}},
            },
        }
    },
    "c": {
        "Thing": {
            "type": "object",
            "required": ["id"],
            "properties": {
                "id": {"type": "string"},
                "size": {"type": "integer"},
                "state": {"type": "string", "enum": ["open", "done"]},
                "owner": {"oneOf": [{"$ref": "#/c/Person"}, {"type": "null"}]},
            },
        },
        "Person": {"type": "object", "properties": {"name": {"type": "string"}}},
        "New": {
            "type": "object",
            "required": ["title"],
            "properties": {
                "title": {"type": "string"},
                "kind": {"type": ["string", "null"], "enum": ["a", "off", None]},
            },
        },
    },
}


def _found(change: Any) -> set[str]:
    after = copy.deepcopy(BASE)
    change(after)
    return ab.compare({"openapi.yaml": json.dumps(BASE)}, {"openapi.yaml": json.dumps(after)})


def _op(doc: Any, method: str) -> Any:
    return doc["paths"]["/things/{id}"][method]


BREAKS = {
    "operation removed": lambda d: d["paths"]["/things/{id}"].pop("get"),
    "parameter `query q` removed": lambda d: _op(d, "get")["parameters"].clear(),
    "parameter `query q` now required": lambda d: _op(d, "get")["parameters"][0].update(required=True),
    "answer 201 removed": lambda d: _op(d, "post")["responses"].pop("201"),
    "Thing.size: property removed": lambda d: d["c"]["Thing"]["properties"].pop("size"),
    "Person.name: property removed": lambda d: d["c"]["Person"]["properties"].pop("name"),
    "Thing.size: type changed from integer to string": lambda d: d["c"]["Thing"]["properties"]["size"].update(
        type="string"
    ),
    "Thing.id: no longer always present": lambda d: d["c"]["Thing"].update(required=[]),
    "Thing.id: type changed from string to null/string": lambda d: d["c"]["Thing"]["properties"]["id"].update(
        type=["string", "null"]
    ),
    "New.kind: now required": lambda d: d["c"]["New"].update(required=["title", "kind"]),
    "New.title: type changed from string to integer": lambda d: d["c"]["New"]["properties"]["title"].update(
        type="integer"
    ),
    'New.kind: value "off" removed': lambda d: d["c"]["New"]["properties"]["kind"].update(enum=["a", None]),
    "New: unknown properties are now refused": lambda d: d["c"]["New"].update(additionalProperties=False),
}


@pytest.mark.parametrize("expected", sorted(BREAKS))
def test_a_break_is_named(expected: str) -> None:
    found = _found(BREAKS[expected])
    assert any(line.endswith(expected) for line in found), found


ADDITIONS = {
    "operation": lambda d: d["paths"].update({"/new": {"get": {"responses": {"200": {}}}}}),
    "optional parameter": lambda d: _op(d, "get")["parameters"].append(
        {"in": "query", "name": "page", "schema": {"type": "integer"}}
    ),
    "response property": lambda d: d["c"]["Thing"]["properties"].update(extra={"type": "string"}),
    "response value": lambda d: d["c"]["Thing"]["properties"]["state"].update(enum=["open", "done", "new"]),
    "request value": lambda d: d["c"]["New"]["properties"]["kind"].update(enum=["a", "b", "off", None]),
    "optional request property": lambda d: d["c"]["New"]["properties"].update(note={"type": "string"}),
    "request made optional": lambda d: d["c"]["New"].update(required=[]),
    "a path parameter renamed": lambda d: d["paths"].update(
        {"/things/{thing}": d["paths"].pop("/things/{id}")}
    ),
}


@pytest.mark.parametrize("addition", sorted(ADDITIONS))
def test_an_addition_is_not_a_break(addition: str) -> None:
    assert _found(ADDITIONS[addition]) == set()


def test_quoting_a_word_yaml_1_1_reads_as_a_boolean_changes_nothing() -> None:
    before = "title: T\ntype: object\nproperties: {mode: {type: string, enum: [off, on]}}\n"
    after = before.replace("[off, on]", '["off", "on"]')
    assert ab.compare({"schemas/t.schema.json": before}, {"schemas/t.schema.json": after}) == set()


def test_a_schema_file_s_definitions_are_compared_and_a_removed_file_is_named() -> None:
    before = {"title": "T", "$defs": {"part": {"type": "object", "properties": {"a": {"type": "string"}}}}}
    after = {"title": "T", "$defs": {"part": {"type": "object", "properties": {}}}}
    name = "schemas/t.schema.json"
    assert ab.compare({name: json.dumps(before)}, {name: json.dumps(after)}) == {
        f"{name} part.a: property removed"
    }
    assert ab.compare({name: json.dumps(before)}, {}) == {f"{name} (file): removed"}


def test_the_real_contract_shows_a_removed_operation() -> None:
    text = (ROOT / "packages" / "contracts" / "openapi.yaml").read_text(encoding="utf-8")
    after = yaml.safe_load(text)
    del after["paths"]["/me"]["get"]
    found = ab.compare({"openapi.yaml": text}, {"openapi.yaml": yaml.safe_dump(after)})
    assert "openapi.yaml GET /me: operation removed" in found


def test_the_highest_release_is_the_base_and_the_allowlist_needs_reasons() -> None:
    refs = ["x\trefs/tags/v0.9.9", "y\trefs/tags/v0.10.0", "z\trefs/tags/v0.10.0-rc1", ""]
    assert ab.latest_tag(refs) == "v0.10.0"
    assert ab.latest_tag(["nothing"]) == ""
    assert ab.allowed((ROOT / "tools" / "api_breaking_allow.yaml").read_text(encoding="utf-8")) is not None
    with pytest.raises(SystemExit):
        ab.allowed('- change: "x"\n')


def test_the_ci_compares_with_the_last_release() -> None:
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    runs = "\n".join(step.get("run", "") for step in ci["jobs"]["contracts"]["steps"])
    assert 'tools/api_breaking.py check --base "$base"' in runs
