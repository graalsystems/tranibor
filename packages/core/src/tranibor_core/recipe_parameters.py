# SPDX-License-Identifier: Apache-2.0
"""A recipe's parameters are a form, not code (ADR 0334 §5, S102-05): what a recipe declares, and its values.

**What it declares.** A recipe (`tranibor_core.make.Recipe`) may carry `parameters`, a JSON Schema in the
closed subset of ADR 0314 §1 that a records manifest uses for a record (`tranibor_core.artifact_records`),
with two shapes of its own:

    {"type": "object",
     "properties": {
         "since": {"type": "string", "format": "date", "title": "From"},
         "cards": {"type": "array", "items": {"type": "string", "maxLength": 32}, "maxItems": 4},
         "mapping": {"type": "array", "maxItems": 200, "title": "Category to type",
                     "items": {"type": "object",
                               "properties": {"category": {"type": "string"},
                                              "kind": {"type": "string",
                                                       "options_from": {"connector": "target",
                                                                        "operation": "list_kinds"}}},
                               "required": ["category", "kind"]}}},
     "required": ["since"]}

- a **scalar**: a string (`maxLength`), a date, a closed enum of strings, a number or an integer (`minimum`,
  `maximum`) or a boolean, read by the records' own reader (`artifact_records.read_field`);
- a **list of strings**: `{"type": "array", "items": <a string, a date or a closed enum>}`, at most
  `MAX_LIST_ITEMS` values (`maxItems` lowers it);
- a **table**: `{"type": "array", "items": {"type": "object", "properties": ...}}`, rows of at most
  `MAX_COLUMNS` scalar columns, at most `MAX_ROWS` rows (`maxItems` lowers it). A string column may carry
  `options_from: {connector, operation}`: the console offers the values a read of that operation gives, as
  the recipe's owner (`services.recipe_params`), so the person picks and does not type.

At most `MAX_PARAMETERS` parameters. Every parameter and column may carry a `title` and a `description`, the
words of the form. Nothing else: no nested object, no free JSON, no other keyword. The contract is
`packages/contracts/schemas/recipe-parameters.schema.json`; `read_parameters` also checks what it cannot say
(`required` names declared properties, `minimum` is not above `maximum`).

**Its values** (`params`) are kept beside the recipe, outside the script and its digest: changing one changes
neither, and needs no model. `params_problem` says why values are not values of the parameters, naming the
parameter, the row and the column, never repeating a value. The make job writes them to `params.json` beside
the script (`PARAMS_FILE`), which the script reads.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from .artifact_records import (
    PROPERTY_NAME,
    Field,
    ManifestError,
    read_field,
    value_problem,
)

#: How many parameters a recipe declares (ADR 0334 §5).
MAX_PARAMETERS: Final = 20
#: How many columns a table has, and how many rows it holds (ADR 0334 §5).
MAX_COLUMNS: Final = 8
MAX_ROWS: Final = 200
#: How many values a list of strings holds.
MAX_LIST_ITEMS: Final = 200
#: How long the words of the form are.
MAX_TITLE: Final = 120
MAX_DESCRIPTION: Final = 500
#: The most the values weigh, in canonical JSON: they travel in the make's fields.
MAX_PARAMS_BYTES: Final = 256 * 1024
#: Where the script reads the values, in its own directory (`tranibor-make`).
PARAMS_FILE: Final = "params.json"
#: A connector's and an operation's name in `options_from`.
_NAME: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")

Kind = Literal["string", "number", "integer", "boolean", "date", "enum", "list", "table"]
_SUBSET: Final = "a recipe's parameters"
_WORDS: Final = frozenset({"title", "description"})
#: The order a form declares its parameters in, and a table its columns (S63-156): the platform writes it when
#: it accepts a form (`with_order`), because the database keeps a JSON object's keys in an order of its own.
ORDER_KEY: Final = "x-order"
_SCHEMA_KEYS: Final = frozenset({"type", "properties", "required", "additionalProperties", ORDER_KEY})
_ARRAY_KEYS: Final = frozenset({"type", "items", "maxItems", *_WORDS})
_STRINGS: Final = frozenset({"string", "date", "enum"})


class ParametersError(ManifestError):
    """Parameters that are refused: `where` they are wrong, and `what` is wrong there, as one sentence."""


@dataclass(frozen=True, slots=True)
class OptionsFrom:
    """The read whose answer offers a column's values: an operation of a connector open to the owner."""

    connector: str
    operation: str


@dataclass(frozen=True, slots=True)
class Column:
    """One column of a table: a scalar field, its words, and where its values are offered from."""

    field: Field
    title: str | None = None
    description: str | None = None
    options_from: OptionsFrom | None = None


@dataclass(frozen=True, slots=True)
class Parameter:
    """One parameter: a scalar (`field`), a list of strings (`field` is its item) or a table (`columns`)."""

    name: str
    kind: Kind
    required: bool = False
    field: Field | None = None
    columns: tuple[Column, ...] = ()
    #: A list's or a table's most values or rows.
    max_items: int = 0
    title: str | None = None
    description: str | None = None

    def column(self, name: str) -> Column | None:
        return next((column for column in self.columns if column.field.name == name), None)


@dataclass(frozen=True, slots=True)
class Parameters:
    """The parameters a recipe declares, in the order it declares them."""

    parameters: tuple[Parameter, ...]

    def parameter(self, name: str) -> Parameter | None:
        return next((parameter for parameter in self.parameters if parameter.name == name), None)

    def options_from(self, parameter: str, column: str) -> OptionsFrom | None:
        """Where the values of a table's column are offered from, or `None` when it names no read."""
        found = self.parameter(parameter)
        cell = found.column(column) if found is not None else None
        return cell.options_from if cell is not None else None


# -- what it declares ---------------------------------------------------------------------------------------


def with_order(value: Any) -> Any:
    """`value` with the order of its parameters and of each table's columns, as `x-order` (S63-156): what
    the platform stores when it accepts a form, while the order is still the one it was written in. A form
    that already says its order keeps it; anything that is not a form is handed back as it is."""
    if not isinstance(value, Mapping) or not isinstance(value.get("properties"), Mapping):
        return value
    shaped = ordered(value)
    properties = {
        name: (
            {**spec, "items": with_order(spec["items"])}
            if isinstance(spec, Mapping) and isinstance(spec.get("items"), Mapping)
            else spec
        )
        for name, spec in shaped["properties"].items()
    }
    return {**shaped, "properties": properties, ORDER_KEY: list(properties)}


def ordered(value: Any) -> Any:
    """`value` with its parameters, and each table's columns, in the order its `x-order` says: what a reader
    is served, since the database hands an object's keys back in its own order (S63-156). Names `x-order`
    leaves out follow, in the order they came; a form without it, or that is not a form, is handed back as it
    is."""
    if not isinstance(value, Mapping) or not isinstance(value.get("properties"), Mapping):
        return value
    properties: Mapping[str, Any] = value["properties"]
    said = value.get(ORDER_KEY)
    first = [n for n in said if isinstance(n, str) and n in properties] if isinstance(said, list) else []
    names = list(dict.fromkeys([*first, *properties]))
    return {
        **value,
        "properties": {
            name: (
                {**spec, "items": ordered(spec["items"])}
                if isinstance(spec, Mapping) and isinstance(spec.get("items"), Mapping)
                else spec
            )
            for name, spec in ((n, properties[n]) for n in names)
        },
    }


def _order(where: str, value: Mapping[str, Any], properties: Mapping[str, Any]) -> None:
    """`x-order`, when given, names each declared property once, and nothing else."""
    if ORDER_KEY not in value:
        return
    said = value[ORDER_KEY]
    if (
        not isinstance(said, list)
        or not all(isinstance(n, str) for n in said)
        or sorted(said) != sorted(str(n) for n in properties)
    ):
        raise ParametersError(where, "`x-order` lists each declared property once, in the form's order")


def read_parameters(value: Any) -> Parameters:
    """The parameters `value` (parsed JSON) declares, in the order its `x-order` says, or `ParametersError`
    naming what is wrong and where."""
    where = "the recipe's parameters"
    try:
        return _read(where, ordered(value))
    except ParametersError:
        raise
    except ManifestError as error:  # the records' reader, on a scalar: the same sentence, our type
        raise ParametersError(error.where, error.what) from error


def _read(where: str, value: Any) -> Parameters:
    if not isinstance(value, Mapping):
        raise ParametersError(where, 'they are a JSON Schema object: `{"type": "object", "properties": ...}`')
    _only(where, value, _SCHEMA_KEYS, "the parameters' schema")
    if value.get("type") != "object":
        raise ParametersError(where, 'their `type` is "object": the values are one object')
    if "additionalProperties" in value and value["additionalProperties"] is not False:
        raise ParametersError(where, "`additionalProperties` is `false` or left out: only declared values")
    properties = value.get("properties")
    if not isinstance(properties, Mapping) or not properties:
        raise ParametersError(where, "`properties` is an object that declares at least one parameter")
    if len(properties) > MAX_PARAMETERS:
        raise ParametersError(
            where,
            f"they declare {len(properties)} parameters, and a recipe declares at most {MAX_PARAMETERS}",
        )
    _order(where, value, properties)
    named = _required(where, value.get("required", []), properties)
    return Parameters(
        tuple(_parameter(where, str(name), spec, required=name in named) for name, spec in properties.items())
    )


def _only(where: str, value: Mapping[str, Any], allowed: frozenset[str], what: str) -> None:
    extra = sorted(str(key) for key in value if key not in allowed)
    if extra:
        offered = ", ".join(f"`{key}`" for key in sorted(allowed))
        raise ParametersError(
            where, f"`{extra[0]}` is not a key of {what}, which has {offered} and nothing else"
        )


def _required(where: str, required: Any, properties: Mapping[str, Any]) -> list[str]:
    if not isinstance(required, Sequence) or isinstance(required, str):
        raise ParametersError(where, "`required` is a list of the names of declared properties")
    named: list[str] = []
    for each in required:
        if not isinstance(each, str) or each not in properties:
            raise ParametersError(where, f"`required` names `{each}`, which is not a declared property")
        if each in named:
            raise ParametersError(where, f"`required` names `{each}` twice")
        named.append(each)
    return named


def _words(at: str, value: Mapping[str, Any]) -> tuple[str | None, str | None]:
    title, description = value.get("title"), value.get("description")
    if title is not None and (not isinstance(title, str) or not 1 <= len(title) <= MAX_TITLE):
        raise ParametersError(at, f"`title` is a text of 1 to {MAX_TITLE} characters")
    if description is not None and (
        not isinstance(description, str) or not 1 <= len(description) <= MAX_DESCRIPTION
    ):
        raise ParametersError(at, f"`description` is a text of 1 to {MAX_DESCRIPTION} characters")
    return title, description


def _bare(value: Mapping[str, Any], *keys: str) -> dict[str, Any]:
    """`value` without the keys the records' reader does not know (the words of the form, `options_from`)."""
    return {key: each for key, each in value.items() if key not in _WORDS and key not in keys}


def _name(at: str, name: str) -> None:
    if not PROPERTY_NAME.fullmatch(name):
        raise ParametersError(
            at, "a name is letters, digits and `_`, starts with a letter or `_`, 64 characters at most"
        )


def _parameter(where: str, name: str, value: Any, *, required: bool) -> Parameter:
    at = f"{where}, parameter `{name}`"
    _name(at, name)
    if not isinstance(value, Mapping):
        raise ParametersError(at, "a parameter is a JSON Schema object")
    title, description = _words(at, value)
    if value.get("type") != "array":
        if "options_from" in value:
            raise ParametersError(at, "`options_from` is a column's: a table's column offers values")
        field = read_field(where, name, _bare(value), required=required, subset=_SUBSET)
        return Parameter(name, field.kind, required, field=field, title=title, description=description)
    _only(at, value, _ARRAY_KEYS, "a list or a table")
    items = value.get("items")
    if not isinstance(items, Mapping):
        raise ParametersError(at, "`items` says what a list holds: a string, or a table's row object")
    if items.get("type") == "object":
        columns = _columns(at, items)
        return Parameter(
            name,
            "table",
            required,
            columns=columns,
            max_items=_most(at, value, MAX_ROWS, "rows"),
            title=title,
            description=description,
        )
    if "options_from" in items:
        raise ParametersError(at, "`options_from` is a column's: a table's column offers values")
    item = read_field(at, "items", _bare(items), required=False, subset=_SUBSET)
    if item.kind not in _STRINGS:
        raise ParametersError(at, "a list holds strings: a text, a date or a closed enum; a table holds rows")
    return Parameter(
        name,
        "list",
        required,
        field=item,
        max_items=_most(at, value, MAX_LIST_ITEMS, "values"),
        title=title,
        description=description,
    )


def _most(at: str, value: Mapping[str, Any], ceiling: int, what: str) -> int:
    most = value.get("maxItems", ceiling)
    if not isinstance(most, int) or isinstance(most, bool) or not 1 <= most <= ceiling:
        raise ParametersError(
            at, f"`maxItems` is a whole number from 1 to {ceiling}: it holds {ceiling} {what} at most"
        )
    return most


def _columns(at: str, items: Mapping[str, Any]) -> tuple[Column, ...]:
    where = f"{at}, its row"
    _only(where, items, _SCHEMA_KEYS, "a table's row")
    if "additionalProperties" in items and items["additionalProperties"] is not False:
        raise ParametersError(
            where, "`additionalProperties` is `false` or left out: a row has its columns only"
        )
    properties = items.get("properties")
    if not isinstance(properties, Mapping) or not properties:
        raise ParametersError(where, "`properties` declares the table's columns, at least one")
    if len(properties) > MAX_COLUMNS:
        raise ParametersError(
            where, f"it declares {len(properties)} columns, and a table has at most {MAX_COLUMNS}"
        )
    _order(where, items, properties)
    named = _required(where, items.get("required", []), properties)
    return tuple(_column(at, str(name), spec, required=name in named) for name, spec in properties.items())


def _column(at: str, name: str, value: Any, *, required: bool) -> Column:
    where = f"{at}, column `{name}`"
    _name(where, name)
    if not isinstance(value, Mapping):
        raise ParametersError(where, "a column is a JSON Schema object of a scalar")
    if value.get("type") in ("array", "object"):
        raise ParametersError(where, "a column holds one scalar: a table holds no list and no table")
    title, description = _words(where, value)
    field = read_field(at, name, _bare(value, "options_from"), required=required, subset=_SUBSET)
    source = _options_from(where, value.get("options_from")) if "options_from" in value else None
    if source is not None and field.kind != "string":
        raise ParametersError(where, '`options_from` is a string column\'s (`"type": "string"`)')
    return Column(field, title=title, description=description, options_from=source)


def _options_from(where: str, value: Any) -> OptionsFrom:
    if not isinstance(value, Mapping) or set(value) != {"connector", "operation"}:
        raise ParametersError(
            where, '`options_from` is `{"connector": ..., "operation": ...}` and nothing else'
        )
    connector, operation = value["connector"], value["operation"]
    if not all(isinstance(each, str) and _NAME.fullmatch(each) for each in (connector, operation)):
        raise ParametersError(
            where, "`options_from` names a connector and one of its operations by their names"
        )
    return OptionsFrom(str(connector), str(operation))


# -- its values ---------------------------------------------------------------------------------------------


def params_problem(parameters: Parameters, values: Any) -> str | None:
    """Why `values` are not values of `parameters`, as a sentence that names the parameter (and the row and
    the column of a table); `None` when they are. Every `required` parameter has a value; `null` is no value:
    a parameter without one is left out. The sentence never repeats a value."""
    if not isinstance(values, Mapping):
        return "the parameters' values are a JSON object, one value per parameter"
    if len(json.dumps(values, separators=(",", ":"), ensure_ascii=False).encode("utf-8")) > MAX_PARAMS_BYTES:
        return f"the parameters' values weigh more than {MAX_PARAMS_BYTES // 1024} KiB"
    for key in values:
        if parameters.parameter(str(key)) is None:
            return f"`{key}` is not a parameter of this recipe"
    for parameter in parameters.parameters:
        if parameter.name not in values:
            if parameter.required:
                return f"`{parameter.name}` is required"
            continue
        problem = _problem(parameter, values[parameter.name])
        if problem is not None:
            return f"`{parameter.name}`{problem}"
    return None


def _problem(parameter: Parameter, value: Any) -> str | None:
    if parameter.kind not in ("list", "table"):
        assert parameter.field is not None
        said = value_problem(parameter.field, value)
        return f" {said}" if said else None
    if not isinstance(value, list):
        return " is a list" if parameter.kind == "list" else " is a table: a list of rows"
    if len(value) > parameter.max_items:
        what = "values" if parameter.kind == "list" else "rows"
        return f" holds {len(value)} {what}, and at most {parameter.max_items}"
    for position, each in enumerate(value, start=1):
        if parameter.kind == "list":
            assert parameter.field is not None
            said = value_problem(parameter.field, each)
            if said:
                return f", value {position}, {said}"
            continue
        said = _row_problem(parameter, each)
        if said:
            return f", row {position}: {said}"
    return None


def _row_problem(parameter: Parameter, row: Any) -> str | None:
    if not isinstance(row, Mapping):
        return "a row is a JSON object of its columns"
    for key in row:
        if parameter.column(str(key)) is None:
            return f"`{key}` is not a column of this table"
    for column in parameter.columns:
        field = column.field
        if field.name not in row:
            if field.required:
                return f"`{field.name}` is required"
            continue
        said = value_problem(field, row[field.name])
        if said:
            return f"`{field.name}` {said}"
    return None


def checked(parameters: Any, values: Any) -> tuple[Parameters | None, dict[str, Any]]:
    """The parameters a recipe declares and its values, both read; `ParametersError` otherwise. No parameters
    and no values is a recipe without a form; values without parameters are refused."""
    if parameters is None:
        if values:
            raise ParametersError("the recipe's parameters", "values are given, and the recipe declares none")
        return None, {}
    read = read_parameters(parameters)
    given = {} if values is None else values
    problem = params_problem(read, given)
    if problem is not None:
        raise ParametersError("the recipe's parameters", problem)
    return read, dict(given)


__all__ = [
    "MAX_COLUMNS",
    "MAX_DESCRIPTION",
    "MAX_LIST_ITEMS",
    "MAX_PARAMETERS",
    "MAX_PARAMS_BYTES",
    "MAX_ROWS",
    "MAX_TITLE",
    "ORDER_KEY",
    "PARAMS_FILE",
    "Column",
    "OptionsFrom",
    "Parameter",
    "Parameters",
    "ParametersError",
    "checked",
    "ordered",
    "params_problem",
    "read_parameters",
    "with_order",
]
