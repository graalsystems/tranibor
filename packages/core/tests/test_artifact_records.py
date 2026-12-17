# SPDX-License-Identifier: Apache-2.0
"""A page declares its records in a manifest, and a manifest outside the closed subset is refused with a
sentence that says what is wrong and where (S97-09a, ADR 0314 §1 and §2).

The contract (`artifact-records.schema.json`) and the platform's reading (`read_manifest`) say the same: every
manifest accepted here validates against the schema, and every refusal the schema can express is the schema's
too. What the schema cannot say (`required` naming an undeclared property, `minimum` above `maximum`, a
collection named twice) is refused by the platform alone, and listed as such.
"""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator
from tranibor_core.artifact_records import (
    MANIFEST_TYPE,
    MAX_COLLECTIONS,
    MAX_PROPERTIES,
    Collection,
    Field,
    Manifest,
    ManifestError,
    manifest_in_page,
    read_manifest,
    record_problem,
)

SCHEMA = Draft202012Validator(contracts.load_schema("artifact-records.schema.json"))
EXAMPLE: dict[str, Any] = json.loads(
    (contracts.schemas_dir() / "examples" / "artifact-records.example.json").read_text(encoding="utf-8")
)


def _page(*manifests: str, kind: str = MANIFEST_TYPE) -> str:
    scripts = "".join(f'<script type="{kind}">{manifest}</script>' for manifest in manifests)
    return f"<!doctype html><html><head>{scripts}</head><body><h1>Checklist</h1></body></html>"


def _changed(path: list[Any], value: Any) -> dict[str, Any]:
    """The contract's example with the value at `path` replaced (`...` removes it)."""
    manifest = copy.deepcopy(EXAMPLE)
    target: Any = manifest
    for key in path[:-1]:
        target = target[key]
    if value is ...:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return manifest


def _schema_accepts(manifest: Any) -> bool:
    return SCHEMA.is_valid(manifest)


def test_the_contracts_example_is_read_field_by_field() -> None:
    assert _schema_accepts(EXAMPLE)
    manifest = read_manifest(EXAMPLE)
    assert [c.name for c in manifest.collections] == ["steps", "hours"]
    steps = manifest.collection("steps")
    assert steps is not None and steps.scope == "shared"
    assert steps.fields == (
        Field("label", "string", required=True, max_length=200),
        Field("done", "boolean"),
        Field("due", "date"),
        Field("state", "enum", choices=("todo", "doing", "done")),
    )
    hours = manifest.collection("hours")
    assert hours == Collection(
        "hours",
        "private",
        (
            Field("day", "date", required=True),
            Field("spent", "number", required=True, minimum=0, maximum=24),
            Field("breaks", "integer", minimum=0, maximum=10),
        ),
    )
    assert hours.field("spent") is not None and hours.field("nothing") is None
    assert manifest.collection("nothing") is None


def test_a_page_carries_its_manifest_in_one_inert_script_element() -> None:
    manifest = manifest_in_page(_page(json.dumps(EXAMPLE)))
    assert isinstance(manifest, Manifest) and len(manifest.collections) == 2
    # The type is read as a browser reads it: case and surrounding spaces do not matter.
    upper = _page(json.dumps(EXAMPLE), kind=f"  {MANIFEST_TYPE.upper()} ")
    assert manifest_in_page(upper) == manifest
    # A page without one declares no records, whatever else its scripts hold.
    assert manifest_in_page("<!doctype html><p>No records here.</p>") is None
    assert manifest_in_page(_page(json.dumps(EXAMPLE), kind="application/json")) is None
    assert manifest_in_page(_page("console.log(1)", kind="module")) is None
    # Written in a comment, it is no element.
    assert manifest_in_page(f'<!-- <script type="{MANIFEST_TYPE}">{{}}</script> -->') is None


@pytest.mark.parametrize(
    ("page", "said"),
    [
        (_page(json.dumps(EXAMPLE), json.dumps(EXAMPLE)), "holds 2 `<script"),
        (f'<html><script type="{MANIFEST_TYPE}">{json.dumps(EXAMPLE)}', "never closed"),
        (_page('{"collections": [}'), "it is not JSON: Expecting value at line 1, column 18"),
        (_page('{"collections": [], "collections": []}'), "the key `collections` is written twice"),
        (_page('{"collections": [{"name": "a", "scope": "shared", "schema": NaN}]}'), "`NaN` is not a JSON"),
    ],
)
def test_a_page_whose_manifest_cannot_be_read_is_refused(page: str, said: str) -> None:
    with pytest.raises(ManifestError) as refused:
        manifest_in_page(page)
    assert refused.value.where == "the records manifest"
    assert said in str(refused.value)


#: (what is changed in the example, where the refusal says it is, what it says, whether the contract says so
#: too). `False` marks what only the platform can check.
REFUSALS: list[tuple[Any, str, str, bool]] = [
    ([], "the records manifest", "it is a JSON object", True),
    (
        {"collections": [], "version": 1},
        "the records manifest",
        "`version` is not a key of the manifest",
        True,
    ),
    ({"collections": []}, "the records manifest", "`collections` is empty", True),
    ({"collections": "steps"}, "the records manifest", "`collections` is a list", True),
    (
        (["collections", 0, "colour"], "blue"),
        'collection "steps"',
        "`colour` is not a key of a collection",
        True,
    ),
    ((["collections", 0, "name"], "Steps!"), 'collection "Steps!"', "`name` is lower-case letters", True),
    ((["collections", 0, "name"], ...), "collection 1", "`name` is lower-case letters", True),
    (
        (["collections", 1, "name"], "steps"),
        "the records manifest",
        'the collection "steps" is declared twice',
        False,
    ),
    ((["collections", 0, "scope"], "public"), 'collection "steps"', '`scope` is "shared"', True),
    (
        (["collections", 0, "schema"], "object"),
        'collection "steps"',
        "`schema` is a JSON Schema object",
        True,
    ),
    (
        (["collections", 0, "schema", "type"], "array"),
        'collection "steps"',
        'the schema\'s `type` is "object"',
        True,
    ),
    (
        (["collections", 0, "schema", "$id"], "x"),
        'collection "steps"',
        "`$id` is not a key of a collection's schema",
        True,
    ),
    (
        (["collections", 0, "schema", "additionalProperties"], True),
        'collection "steps"',
        "`additionalProperties` is `false` or left out",
        True,
    ),
    (
        (["collections", 0, "schema", "properties"], {}),
        'collection "steps"',
        "declares at least one property",
        True,
    ),
    (
        (["collections", 0, "schema", "required"], ["label", "colour"]),
        'collection "steps"',
        "`required` names `colour`, which is not a declared property",
        False,
    ),
    (
        (["collections", 0, "schema", "required"], ["label", "label"]),
        'collection "steps"',
        "names `label` twice",
        True,
    ),
    (
        (["collections", 0, "schema", "properties", "label", "type"], "datetime"),
        'collection "steps", property `label`',
        '`type` is `"datetime"`, and a property is a string',
        True,
    ),
    (
        (["collections", 0, "schema", "properties", "label"], {"type": "object", "properties": {}}),
        'collection "steps", property `label`',
        "a record holds no object",
        True,
    ),
    (
        (["collections", 0, "schema", "properties", "label"], {"type": "array"}),
        'collection "steps", property `label`',
        "a record holds no array",
        True,
    ),
    (
        (["collections", 0, "schema", "properties", "label", "pattern"], "^a"),
        'collection "steps", property `label`',
        "`pattern` is not a keyword of a string property",
        True,
    ),
    (
        (["collections", 0, "schema", "properties", "label", "maxLength"], 0),
        'collection "steps", property `label`',
        "`maxLength` is a whole number from 1 to 16384",
        True,
    ),
    (
        (["collections", 0, "schema", "properties", "due", "format"], "date-time"),
        'collection "steps", property `due`',
        'the only `format` is "date"',
        True,
    ),
    (
        (["collections", 0, "schema", "properties", "state", "enum"], ["todo", "todo"]),
        'collection "steps", property `state`',
        '`enum` lists "todo" twice',
        True,
    ),
    (
        (["collections", 0, "schema", "properties", "state", "enum"], [1, 2]),
        'collection "steps", property `state`',
        "each value of `enum` is a text",
        True,
    ),
    (
        (["collections", 0, "schema", "properties", "state", "type"], "integer"),
        'collection "steps", property `state`',
        "a closed enum is of strings",
        True,
    ),
    (
        (["collections", 1, "schema", "properties", "spent", "minimum"], 30),
        'collection "hours", property `spent`',
        "`minimum` (30) is above `maximum` (24)",
        False,
    ),
    (
        (["collections", 1, "schema", "properties", "breaks", "maximum"], 2.5),
        'collection "hours", property `breaks`',
        "`maximum` of an integer is a whole number",
        True,
    ),
    (
        (["collections", 1, "schema", "properties", "spent", "minimum"], "0"),
        'collection "hours", property `spent`',
        "`minimum` is a number",
        True,
    ),
    (
        (["collections", 1, "schema", "properties", "spent", "default"], 8),
        'collection "hours", property `spent`',
        "`default` is not a keyword of a number property",
        True,
    ),
    (
        (["collections", 1, "schema", "properties", "2fast"], {"type": "boolean"}),
        'collection "hours", property `2fast`',
        "a property's name is letters, digits and `_`",
        True,
    ),
]


@pytest.mark.parametrize(("change", "where", "said", "contract_too"), REFUSALS)
def test_a_manifest_outside_the_closed_subset_is_refused_with_where_and_what(
    change: Any, where: str, said: str, contract_too: bool
) -> None:
    manifest = _changed(*change) if isinstance(change, tuple) else change
    with pytest.raises(ManifestError) as refused:
        read_manifest(manifest)
    assert refused.value.where.endswith(where) and refused.value.where.startswith("the records manifest")
    assert said in refused.value.what, str(refused.value)
    assert str(refused.value) == f"{refused.value.where}: {refused.value.what}"
    assert _schema_accepts(manifest) is not contract_too, "the contract and the platform disagree"


def _collection(name: str, properties: int) -> dict[str, Any]:
    return {
        "name": name,
        "scope": "private",
        "schema": {"type": "object", "properties": {f"p{i}": {"type": "boolean"} for i in range(properties)}},
    }


def test_twenty_collections_of_fifty_properties_are_the_most_a_page_declares() -> None:
    most = {"collections": [_collection(f"c{i}", MAX_PROPERTIES) for i in range(MAX_COLLECTIONS)]}
    assert _schema_accepts(most)
    assert len(read_manifest(most).collections) == MAX_COLLECTIONS

    one_collection_more = {"collections": [*most["collections"], _collection("extra", 1)]}
    with pytest.raises(ManifestError, match="it declares 21 collections, and a page declares at most 20"):
        read_manifest(one_collection_more)
    assert not _schema_accepts(one_collection_more)

    one_property_more = {"collections": [_collection("wide", MAX_PROPERTIES + 1)]}
    with pytest.raises(ManifestError, match="declares 51 properties, and a record has at most 50") as refused:
        read_manifest(one_property_more)
    assert refused.value.where == 'the records manifest, collection "wide"'
    assert not _schema_accepts(one_property_more)


def test_an_enum_without_a_type_and_a_string_without_bounds_are_read() -> None:
    manifest = read_manifest(
        {
            "collections": [
                {
                    "name": "votes",
                    "scope": "shared",
                    "schema": {
                        "type": "object",
                        "properties": {"choice": {"enum": ["yes", "no"]}, "note": {"type": "string"}},
                    },
                }
            ]
        }
    )
    votes = manifest.collection("votes")
    assert votes is not None
    assert votes.fields == (Field("choice", "enum", choices=("yes", "no")), Field("note", "string"))


# ───────────────────────── a record against its collection (S97-09b) ─────────────────────────


def _example(name: str) -> Collection:
    collection = read_manifest(EXAMPLE).collection(name)
    assert collection is not None
    return collection


@pytest.mark.parametrize(
    ("collection", "data", "said"),
    [
        ("steps", ["Order the chairs"], 'a record of "steps" is a JSON object of its properties'),
        ("steps", {"label": "Chairs", "colour": "red"}, '`colour` is not a property of "steps"'),
        ("steps", {"done": True}, "`label` is required"),
        ("steps", {"label": "x" * 201}, "`label` is at most 200 characters"),
        ("steps", {"label": 7}, "`label` is a text"),
        ("steps", {"label": "Chairs", "done": "yes"}, "`done` is true or false"),
        ("steps", {"label": "Chairs", "due": "17/12/2026"}, "`due` is a date, written YYYY-MM-DD"),
        ("steps", {"label": "Chairs", "due": "2026-02-30"}, "`due` is a date, written YYYY-MM-DD"),
        ("steps", {"label": "Chairs", "state": "lost"}, "`state` is one of todo, doing, done"),
        ("hours", {"day": "2026-12-17"}, "`spent` is required"),
        ("hours", {"day": "2026-12-17", "spent": True}, "`spent` is a number"),
        ("hours", {"day": "2026-12-17", "spent": float("nan")}, "`spent` is a number"),
        ("hours", {"day": "2026-12-17", "spent": 25}, "`spent` is at most 24"),
        ("hours", {"day": "2026-12-17", "spent": -1}, "`spent` is at least 0"),
        ("hours", {"day": "2026-12-17", "spent": 2, "breaks": 1.5}, "`breaks` is a whole number"),
    ],
)
def test_a_record_outside_its_collection_is_told_which_property(
    collection: str, data: Any, said: str
) -> None:
    assert record_problem(_example(collection), data) == said


def test_a_record_inside_its_collection_has_no_problem_and_the_sentence_never_repeats_a_value() -> None:
    assert record_problem(_example("steps"), {"label": "Chairs", "done": False, "due": "2026-12-17"}) is None
    assert record_problem(_example("steps"), {"label": "Chairs", "state": "doing"}) is None
    assert record_problem(_example("hours"), {"day": "2026-12-17", "spent": 7.5, "breaks": 2.0}) is None
    typed = "Ms Example's private phone number"
    problem = record_problem(_example("steps"), {"label": typed, "due": typed})
    assert problem is not None
    assert typed not in problem
