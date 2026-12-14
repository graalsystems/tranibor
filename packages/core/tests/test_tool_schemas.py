# SPDX-License-Identifier: Apache-2.0
"""What a model is shown of a tool's schema says as much in fewer characters (S63-138)."""

from __future__ import annotations

import copy

import jsonschema
from tranibor_core.tool_schemas import concise

GENERATED = {
    "type": "object",
    "title": "request_resourcesArguments",
    "required": ["title", "owner"],
    "properties": {
        "title": {"type": "string", "title": "Title", "description": "The project's title"},
        "owner": {"anyOf": [{"type": "string"}, {"type": "null"}], "title": "Owner", "default": None},
        "end_date": {
            "anyOf": [{"type": "string", "format": "date"}, {"type": "null"}],
            "title": "End Date",
            "default": None,
            "description": "Last day",
        },
        "people": {
            "anyOf": [
                {"type": "array", "items": {"anyOf": [{"type": "integer"}, {"type": "string"}]}},
                {"type": "null"},
            ],
            "default": None,
        },
        "either": {"anyOf": [{"type": "integer"}, {"type": "string"}, {"type": "null"}], "default": None},
        "cleared": {"anyOf": [{"type": "string"}, {"type": "null"}], "title": "Cleared"},
        "weeks": {"type": "integer", "title": "Weeks", "default": 4},
    },
    "additionalProperties": False,
}


def test_titles_and_the_null_of_an_optional_argument_go() -> None:
    shown = concise(GENERATED)
    assert "title" not in shown
    properties = shown["properties"]
    # An argument NAMED `title` is the server's, not the keyword.
    assert properties["title"] == {"type": "string", "description": "The project's title"}
    assert properties["end_date"] == {"type": "string", "format": "date", "description": "Last day"}
    assert properties["people"] == {
        "type": "array",
        "items": {"anyOf": [{"type": "integer"}, {"type": "string"}]},
    }
    assert properties["either"] == {"anyOf": [{"type": "integer"}, {"type": "string"}]}
    assert properties["weeks"] == {"type": "integer", "default": 4}
    assert shown["additionalProperties"] is False


def test_a_null_that_says_something_stays() -> None:
    properties = concise(GENERATED)["properties"]
    nullable = [{"type": "string"}, {"type": "null"}]
    assert properties["owner"] == {"anyOf": nullable, "default": None}  # required: it cannot be left out
    assert properties["cleared"] == {"anyOf": nullable}  # no default: null is not "left out"


def test_the_values_of_the_server_are_not_read_as_schemas() -> None:
    values = {"title": "Kept", "anyOf": [{"title": "Kept too"}]}
    schema = {"type": "object", "properties": {"a": {"enum": [values], "default": values}}}
    assert concise(schema) == schema


def test_a_branch_that_repeats_a_keyword_keeps_its_place() -> None:
    inner, outer = {"type": "string", "description": "inner"}, "outer"
    prop = {"anyOf": [inner, {"type": "null"}], "default": None, "description": outer}
    shown = concise({"type": "object", "properties": {"a": prop}})["properties"]["a"]
    assert shown == {"anyOf": [inner], "description": outer}


def test_what_the_short_schema_accepts_the_announced_one_accepts() -> None:
    before = copy.deepcopy(GENERATED)
    shown = concise(GENERATED)
    assert before == GENERATED  # a copy: the stored definition is pinned
    for arguments in (
        {"title": "a", "owner": None},
        {"title": "a", "owner": "b", "end_date": "2026-12-13", "people": [1, "x"], "either": 2, "weeks": 1},
        {"title": "a", "owner": "b", "cleared": None},
    ):
        jsonschema.validate(arguments, shown)
        jsonschema.validate(arguments, GENERATED)


def test_a_schema_that_is_not_an_object_is_returned() -> None:
    assert concise(True) is True
    assert concise({}) == {}
