# SPDX-License-Identifier: Apache-2.0
"""A page declares its records (S97-09a, ADR 0314 §1): the manifest of collections a page artifact carries,
and its validation.

**Where it travels.** In the page itself: one `<script type="application/tranibor-records+json">` element of
the revision's HTML holds the manifest as JSON. A browser runs no script of a type it does not know, so the
element is inert data; the revision's bytes are the HTML as written, so the digest every read recomputes
(ADR 0049 §5) covers the manifest with no rule of its own, a copy of the revision carries it, and a change of
manifest is a new revision as any other. `manifest_in_page` reads it from the HTML; a page without the element
declares no records (`None`).

**What it says.** The contract is `packages/contracts/schemas/artifact-records.schema.json`:

    {"collections": [{"name": "steps", "scope": "shared",
                      "schema": {"type": "object",
                                 "properties": {"label": {"type": "string", "maxLength": 200},
                                                "done": {"type": "boolean"},
                                                "due": {"type": "string", "format": "date"},
                                                "state": {"type": "string", "enum": ["todo", "done"]},
                                                "hours": {"type": "number", "minimum": 0, "maximum": 24}},
                                 "required": ["label"],
                                 "additionalProperties": false}}]}

At most `MAX_COLLECTIONS` collections, each named once, `shared` by every reader or `private` to each; a
schema in a closed subset of JSON Schema: an object of at most `MAX_PROPERTIES` properties, each a string
(with `maxLength`), a number or an integer (with `minimum` and `maximum`), a boolean, a date (a string of
`"format": "date"`) or a closed enum of strings, with `required`. Nothing else is a record: no nested object,
no array, no free JSON, no other keyword. Records are always closed: `additionalProperties`, when written,
is `false`. `read_manifest` checks what the schema cannot say as well: that `required` names declared
properties, that `minimum` is not above `maximum`, and that no collection is named twice.

**A record against its collection** (S97-09b, ADR 0314 §2 and §5): `record_problem` says why a value is not a
record of a collection, naming the property and never repeating the value; the routes refuse a write with it,
and answer a record kept from an earlier schema as not matching (`matches: false`), never dropped.

**What a refusal says.** `ManifestError`: a sentence that says what is wrong and where (the collection by
its name, or its position when it has none, and the property), for the model that wrote the page and for
whoever reads a refused write.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from typing import Any, Final, Literal

#: The type of the `<script>` element that holds the manifest in the page's HTML.
MANIFEST_TYPE: Final = "application/tranibor-records+json"
#: How many collections a page declares (ADR 0314 §2).
MAX_COLLECTIONS: Final = 20
#: How many properties a collection's record has (ADR 0314 §1).
MAX_PROPERTIES: Final = 50
#: How many values a closed enum lists, and how long each is.
MAX_CHOICES: Final = 100
MAX_CHOICE_CHARS: Final = 200
#: The largest `maxLength` a string may declare: a record is 16 KiB at most (ADR 0314 §2).
MAX_STRING_LENGTH: Final = 16 * 1024

Scope = Literal["shared", "private"]
SCOPES: Final[tuple[Scope, ...]] = ("shared", "private")
Kind = Literal["string", "number", "integer", "boolean", "date", "enum"]
KINDS: Final[tuple[Kind, ...]] = ("string", "number", "integer", "boolean", "date", "enum")

#: A collection's name: what the routes of its records name (`/artifacts/{id}/records/{collection}`).
COLLECTION_NAME: Final = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
#: A property's name: an identifier a page's script reads as a field.
PROPERTY_NAME: Final = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")

#: The keywords each kind of property may carry, besides `type` (and `format` or `enum`, which make it one).
_KEYWORDS: Final[dict[Kind, frozenset[str]]] = {
    "string": frozenset({"type", "maxLength"}),
    "date": frozenset({"type", "format"}),
    "enum": frozenset({"type", "enum"}),
    "number": frozenset({"type", "minimum", "maximum"}),
    "integer": frozenset({"type", "minimum", "maximum"}),
    "boolean": frozenset({"type"}),
}
_MANIFEST_KEYS: Final = frozenset({"collections"})
_COLLECTION_KEYS: Final = frozenset({"name", "scope", "schema"})
_SCHEMA_KEYS: Final = frozenset({"type", "properties", "required", "additionalProperties"})
_OFFERED: Final = (
    'a string (`"type": "string"`, with `maxLength`), a date (`"type": "string", "format": "date"`), '
    "a closed "
    'enum of strings (`"enum": [...]`), a number or an integer (with `minimum` and `maximum`), or a boolean'
)


class ManifestError(ValueError):
    """A manifest that is refused: `where` it is wrong, and `what` is wrong there, as one sentence."""

    def __init__(self, where: str, what: str) -> None:
        super().__init__(f"{where}: {what}")
        self.where = where
        self.what = what


@dataclass(frozen=True, slots=True)
class Field:
    """One property of a collection's record."""

    name: str
    kind: Kind
    required: bool = False
    #: A string's `maxLength`.
    max_length: int | None = None
    #: A number's or an integer's bounds.
    minimum: int | float | None = None
    maximum: int | float | None = None
    #: A closed enum's values.
    choices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Collection:
    """One collection a page declares: its name, its scope and its record's fields."""

    name: str
    scope: Scope
    fields: tuple[Field, ...]

    def field(self, name: str) -> Field | None:
        return next((field for field in self.fields if field.name == name), None)


@dataclass(frozen=True, slots=True)
class Manifest:
    """The collections a page declares, in the order it declares them."""

    collections: tuple[Collection, ...]

    def collection(self, name: str) -> Collection | None:
        return next((collection for collection in self.collections if collection.name == name), None)


# -- the manifest in the page -------------------------------------------------------------------------------


class _Scripts(HTMLParser):
    """Collects the text of every `<script>` element of the manifest's type, as written. A script's text is
    raw text in HTML, delivered as is, so an entity in it stays what the browser would see too."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.found: list[str] = []
        self.open = False
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "script":
            return
        declared = next((value for key, value in attrs if key == "type"), None)
        self.open = (declared or "").strip().lower() == MANIFEST_TYPE
        self._parts = []

    def handle_data(self, data: str) -> None:
        if self.open:
            self._parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self.open:
            self.found.append("".join(self._parts))
            self.open = False


def manifest_in_page(html: str) -> Manifest | None:
    """The manifest the page's HTML holds, validated; `None` for a page that declares no records.

    Refused (`ManifestError`): more than one manifest element, one that is not closed, one that is not JSON,
    or one `read_manifest` refuses."""
    if "tranibor-records" not in html.lower():  # the type must be written out: nothing to parse otherwise
        return None
    scripts = _Scripts()
    scripts.feed(html)
    scripts.close()
    if scripts.open:
        raise ManifestError(
            "the records manifest", f'its `<script type="{MANIFEST_TYPE}">` element is never closed'
        )
    if not scripts.found:
        return None
    if len(scripts.found) > 1:
        raise ManifestError(
            "the records manifest",
            f'the page holds {len(scripts.found)} `<script type="{MANIFEST_TYPE}">` elements: one declares '
            "every collection",
        )
    return read_manifest(_parsed(scripts.found[0]))


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    seen: dict[str, Any] = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError(f"the key `{key}` is written twice in one object")
        seen[key] = value
    return seen


def _no_constant(name: str) -> Any:
    raise ValueError(f"`{name}` is not a JSON value")


def _parsed(text: str) -> Any:
    try:
        return json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    except json.JSONDecodeError as error:
        raise ManifestError(
            "the records manifest",
            f"it is not JSON: {error.msg} at line {error.lineno}, column {error.colno}",
        ) from error
    except ValueError as error:
        raise ManifestError("the records manifest", f"it is not JSON: {error}") from error


# -- what it says -------------------------------------------------------------------------------------------


def read_manifest(value: Any) -> Manifest:
    """The manifest `value` (parsed JSON) declares, or `ManifestError` naming what is wrong and where."""
    where = "the records manifest"
    if not isinstance(value, Mapping):
        raise ManifestError(where, 'it is a JSON object: `{"collections": [...]}`')
    _only(where, value, _MANIFEST_KEYS, "the manifest")
    collections = value.get("collections")
    if not isinstance(collections, Sequence) or isinstance(collections, str):
        raise ManifestError(where, "`collections` is a list of the page's collections")
    if not collections:
        raise ManifestError(where, "`collections` is empty: declare at least one, or leave the manifest out")
    if len(collections) > MAX_COLLECTIONS:
        raise ManifestError(
            where,
            f"it declares {len(collections)} collections, and a page declares at most {MAX_COLLECTIONS}",
        )
    read: list[Collection] = []
    for position, collection in enumerate(collections, start=1):
        made = _collection(position, collection)
        if any(each.name == made.name for each in read):
            raise ManifestError(where, f'the collection "{made.name}" is declared twice')
        read.append(made)
    return Manifest(tuple(read))


def _only(where: str, value: Mapping[str, Any], allowed: frozenset[str], what: str) -> None:
    """Refuses a key `value` may not have: the subset is closed."""
    extra = sorted(str(key) for key in value if key not in allowed)
    if extra:
        offered = ", ".join(f"`{key}`" for key in sorted(allowed))
        raise ManifestError(
            where, f"`{extra[0]}` is not a key of {what}, which has {offered} and nothing else"
        )


def _collection(position: int, value: Any) -> Collection:
    where = f"the records manifest, collection {position}"
    if not isinstance(value, Mapping):
        raise ManifestError(where, 'a collection is an object: `{"name": ..., "scope": ..., "schema": ...}`')
    name = value.get("name")
    if isinstance(name, str) and name:
        where = f'the records manifest, collection "{name}"'
    _only(where, value, _COLLECTION_KEYS, "a collection")
    if not isinstance(name, str) or not COLLECTION_NAME.fullmatch(name):
        raise ManifestError(
            where,
            "`name` is lower-case letters, digits, `-` and `_`, starts with a letter, 64 characters at most",
        )
    scope = value.get("scope")
    if scope not in SCOPES:
        raise ManifestError(
            where, '`scope` is "shared" (one set of records for every reader) or "private" (one per reader)'
        )
    shared: Scope = "shared" if scope == "shared" else "private"
    return Collection(name=name, scope=shared, fields=_schema(where, value.get("schema")))


def _schema(where: str, value: Any) -> tuple[Field, ...]:
    if not isinstance(value, Mapping):
        raise ManifestError(
            where, '`schema` is a JSON Schema object: `{"type": "object", "properties": ...}`'
        )
    _only(where, value, _SCHEMA_KEYS, "a collection's schema")
    if value.get("type") != "object":
        raise ManifestError(where, 'the schema\'s `type` is "object": a record is one object')
    if "additionalProperties" in value and value["additionalProperties"] is not False:
        raise ManifestError(
            where, "`additionalProperties` is `false` or left out: a record has the declared properties only"
        )
    properties = value.get("properties")
    if not isinstance(properties, Mapping) or not properties:
        raise ManifestError(where, "`properties` is an object that declares at least one property")
    if len(properties) > MAX_PROPERTIES:
        raise ManifestError(
            where,
            f"the schema declares {len(properties)} properties, and a record has at most {MAX_PROPERTIES}",
        )
    required = value.get("required", [])
    if not isinstance(required, Sequence) or isinstance(required, str):
        raise ManifestError(where, "`required` is a list of the names of declared properties")
    named: list[str] = []
    for each in required:
        if not isinstance(each, str) or each not in properties:
            raise ManifestError(where, f"`required` names `{each}`, which is not a declared property")
        if each in named:
            raise ManifestError(where, f"`required` names `{each}` twice")
        named.append(each)
    return tuple(_field(where, str(name), spec, required=name in named) for name, spec in properties.items())


def _kind(where: str, value: Mapping[str, Any]) -> Kind:
    declared = value.get("type")
    if "enum" in value:
        if declared not in (None, "string"):
            raise ManifestError(where, 'a closed enum is of strings: its `type`, when written, is "string"')
        return "enum"
    if "format" in value:
        if declared != "string" or value.get("format") != "date":
            raise ManifestError(where, 'the only `format` is "date", on a `"type": "string"`')
        return "date"
    if declared in ("string", "number", "integer", "boolean"):
        kind: Kind = declared
        return kind
    if declared in ("object", "array"):
        raise ManifestError(where, f"a record holds no {declared}: each property is {_OFFERED}")
    raise ManifestError(where, f"`type` is `{json.dumps(declared)}`, and a property is {_OFFERED}")


def _field(where: str, name: str, value: Any, *, required: bool, subset: str = "a records manifest") -> Field:
    at = f"{where}, property `{name}`"
    if not PROPERTY_NAME.fullmatch(name):
        raise ManifestError(
            at,
            "a property's name is letters, digits and `_`, starts with a letter or `_`, "
            "64 characters at most",
        )
    if not isinstance(value, Mapping):
        raise ManifestError(at, f"a property is an object: {_OFFERED}")
    kind = _kind(at, value)
    extra = sorted(str(key) for key in value if key not in _KEYWORDS[kind])
    if extra:
        raise ManifestError(at, f"`{extra[0]}` is not a keyword of a {kind} property in {subset}")
    if kind == "enum":
        return Field(name, kind, required, choices=_choices(at, value["enum"]))
    if kind == "string":
        most = value.get("maxLength")
        if most is not None and (not _an_int(most) or not 1 <= most <= MAX_STRING_LENGTH):
            raise ManifestError(at, f"`maxLength` is a whole number from 1 to {MAX_STRING_LENGTH}")
        return Field(name, kind, required, max_length=most)
    if kind in ("number", "integer"):
        low, high = _bound(at, kind, value, "minimum"), _bound(at, kind, value, "maximum")
        if low is not None and high is not None and low > high:
            raise ManifestError(at, f"`minimum` ({low}) is above `maximum` ({high})")
        return Field(name, kind, required, minimum=low, maximum=high)
    return Field(name, kind, required)


def _an_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _bound(at: str, kind: Kind, value: Mapping[str, Any], key: str) -> int | float | None:
    bound = value.get(key)
    if bound is None:
        return None
    if kind == "integer" and not _an_int(bound):
        raise ManifestError(at, f"`{key}` of an integer is a whole number")
    if not isinstance(bound, int | float) or isinstance(bound, bool):
        raise ManifestError(at, f"`{key}` is a number")
    return bound


def _choices(at: str, value: Any) -> tuple[str, ...]:
    if not isinstance(value, Sequence) or isinstance(value, str) or not value:
        raise ManifestError(at, "`enum` lists the values it allows, at least one")
    if len(value) > MAX_CHOICES:
        raise ManifestError(
            at, f"`enum` lists {len(value)} values, and a closed enum lists at most {MAX_CHOICES}"
        )
    choices: list[str] = []
    for choice in value:
        if not isinstance(choice, str) or not choice or len(choice) > MAX_CHOICE_CHARS:
            raise ManifestError(at, f"each value of `enum` is a text of 1 to {MAX_CHOICE_CHARS} characters")
        if choice in choices:
            raise ManifestError(at, f'`enum` lists "{choice}" twice')
        choices.append(choice)
    return tuple(choices)


# -- a record against its collection (S97-09b) --------------------------------------------------------------

_DATE: Final = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def record_problem(collection: Collection, data: Any) -> str | None:
    """Why `data` is not a record of `collection`, as a sentence that names the property; `None` when it is.

    A record is an object of the declared properties and no other, each of its kind and within its bounds,
    with every `required` one present. `null` is no value: a property without one is left out. The sentence
    never repeats a value, which may be what a reader typed."""
    if not isinstance(data, Mapping):
        return f'a record of "{collection.name}" is a JSON object of its properties'
    for key in data:
        if collection.field(str(key)) is None:
            return f'`{key}` is not a property of "{collection.name}"'
    for field in collection.fields:
        if field.name not in data:
            if field.required:
                return f"`{field.name}` is required"
            continue
        problem = _value_problem(field, data[field.name])
        if problem is not None:
            return f"`{field.name}` {problem}"
    return None


def _value_problem(field: Field, value: Any) -> str | None:
    if field.kind in ("string", "date", "enum"):
        if not isinstance(value, str):
            return "is a text"
        if field.kind == "date":
            return None if _a_date(value) else "is a date, written YYYY-MM-DD"
        if field.kind == "enum":
            return None if value in field.choices else f"is one of {', '.join(field.choices)}"
        if field.max_length is not None and len(value) > field.max_length:
            return f"is at most {field.max_length} characters"
        return None
    if field.kind == "boolean":
        return None if isinstance(value, bool) else "is true or false"
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return "is a number"
    if field.kind == "integer" and not (isinstance(value, int) or value.is_integer()):
        return "is a whole number"
    if field.minimum is not None and value < field.minimum:
        return f"is at least {field.minimum}"
    if field.maximum is not None and value > field.maximum:
        return f"is at most {field.maximum}"
    return None


def read_field(where: str, name: str, value: Any, *, required: bool, subset: str) -> Field:
    """One property of the closed subset (ADR 0314 §1), read as a record's is: what the recipe's
    parameters (ADR 0334 §5, `tranibor_core.recipe_parameters`) declare with the same words. `subset` names,
    in a refusal, what declared it."""
    return _field(where, name, value, required=required, subset=subset)


def value_problem(field: Field, value: Any) -> str | None:
    """Why `value` is not a value of `field`, as the end of a sentence that starts with its name; `None` when
    it is. Never repeats the value."""
    return _value_problem(field, value)


def _a_date(value: str) -> bool:
    if not _DATE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True
