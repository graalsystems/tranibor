"""`tools/gen_contracts.py` types a key matching `patternProperties` in the object's index (ADR 0233).

`requires.connectors.tracker` of a template may be a list while every other connector kind stays a string;
the generated index must accept both, or the console's types would refuse a valid manifest.
"""

from __future__ import annotations

from tools.gen_contracts import Emitter


def test_a_patterned_key_joins_the_index_beside_the_additional_ones() -> None:
    schema = {
        "type": "object",
        "patternProperties": {
            "^tracker$": {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}
        },
        "additionalProperties": {"type": "string"},
    }
    assert "[key: string]: string | Array<string>;" in Emitter(schema).type_of(schema, 0)


def test_patterned_keys_alone_make_the_index() -> None:
    schema = {
        "type": "object",
        "patternProperties": {"^n_": {"type": "integer"}},
        "additionalProperties": False,
    }
    assert "[key: string]: number;" in Emitter(schema).type_of(schema, 0)


def test_an_object_without_patterns_is_unchanged() -> None:
    schema = {"type": "object", "additionalProperties": {"type": "string"}}
    assert "[key: string]: string;" in Emitter(schema).type_of(schema, 0)


def test_a_description_that_holds_a_comment_end_does_not_close_its_comment() -> None:
    """`**/*.lock` in a description closed the `/** */` comment early and broke the generated TypeScript."""
    from tools.gen_contracts import comment

    assert comment("lock files (`**/*.lock`)") == "lock files (`**\\/*.lock`)"
    assert "*/" not in comment("a */ b */")
