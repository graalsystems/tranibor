# SPDX-License-Identifier: Apache-2.0
"""The input schema a model is shown, without what a generator wrote for nobody (S63-138, ADR 0283).

A server built on a typed framework announces, for an optional argument, `{"anyOf": [{"type": "string"},
{"type": "null"}], "title": "End Date", "default": null}`. The title repeats the property's name and the null
says what "not required" already says. Every definition is sent with every request, so this is paid each time.

Only what is SHOWN changes: a call is checked against the schema the server announced, which accepts
everything the shorter one accepts, and the stored definition (ADR 0254) is not touched.
"""

from __future__ import annotations

from typing import Any

#: Keywords whose value is a map of name -> schema: the names are the server's, never keywords.
_SCHEMA_MAPS = ("properties", "patternProperties", "$defs", "definitions", "dependentSchemas")
#: Keywords whose value is one schema (or, for some, a boolean, returned as it is).
_SCHEMAS = ("items", "additionalProperties", "not", "if", "then", "else", "contains", "propertyNames")
#: Keywords whose value is a list of schemas.
_SCHEMA_LISTS = ("anyOf", "oneOf", "allOf", "prefixItems")
_NULL = {"type": "null"}


def concise(schema: Any) -> Any:
    """`schema` without its titles, and without the null of an optional property whose default is null.

    A copy. Values the server wrote (`enum`, `const`, `default`, `examples`) are never looked into. A null
    stays wherever leaving the argument out does not say the same: a required property, or one with no
    default, where null may mean "clear it"."""
    if not isinstance(schema, dict):
        return schema
    out = {key: value for key, value in schema.items() if key != "title" or not isinstance(value, str)}
    for key in _SCHEMA_MAPS:
        if isinstance(out.get(key), dict):
            out[key] = {name: concise(sub) for name, sub in out[key].items()}
    for key in _SCHEMAS:
        if key in out:
            out[key] = concise(out[key])
    for key in _SCHEMA_LISTS:
        if isinstance(out.get(key), list):
            out[key] = [concise(sub) for sub in out[key]]
    if isinstance(out.get("properties"), dict):
        required = out.get("required") or []
        out["properties"] = {
            name: sub if name in required else _without_null(sub) for name, sub in out["properties"].items()
        }
    return out


def _without_null(schema: Any) -> Any:
    """An optional property that defaults to null, without the null: leaving it out says it."""
    if not isinstance(schema, dict) or "default" not in schema or schema["default"] is not None:
        return schema
    branches = schema.get("anyOf")
    if not isinstance(branches, list) or _NULL not in branches:
        return schema
    kept = [branch for branch in branches if branch != _NULL]
    rest = {key: value for key, value in schema.items() if key not in ("anyOf", "default")}
    if len(kept) != 1:
        return {**rest, "anyOf": kept} if kept else schema
    # One branch left: its keywords join the property's, unless both say something of the same keyword.
    if not isinstance(kept[0], dict) or set(kept[0]) & set(rest):
        return {**rest, "anyOf": kept}
    return {**kept[0], **rest}
