# SPDX-License-Identifier: Apache-2.0
"""Does the aggregator's public request schema hold a field nobody has decided on (#3592, ADR 0350)?

The gateway's guard keeps an allowlist of top-level request fields on a provider route
(`PROVIDER_REQUEST_FIELDS`) and records the fields it leaves out on purpose (`ROUTING_FIELDS`). A field the
aggregator adds tomorrow is removed all the same, but nobody would know whether it only shapes the answer or
picks a model. This reads the public schema and fails when a field is in neither list, or when the schema no
longer has the shape read here: a check that cannot read is not a check that passed.

    uv run python tools/check_provider_request_schema.py            # the published schema, no key needed
    uv run python tools/check_provider_request_schema.py FILE.json  # a saved copy
"""

from __future__ import annotations

import json
import pathlib
import sys
import urllib.request
from typing import Any

from tranibor_core.llm_guardrail import PROVIDER_REQUEST_FIELDS, ROUTING_FIELDS

SCHEMA_URL = "https://openrouter.ai/openapi.json"
#: The paths of the schema the gateway's routes can reach.
PATHS = ("/chat/completions", "/responses", "/messages", "/embeddings")


class SchemaShapeError(Exception):
    """The schema does not have the shape this check reads."""


def _fields(schema: dict[str, Any], node: Any, seen: set[str]) -> set[str]:
    """The property names of a request schema, its `$ref` and `allOf`/`anyOf`/`oneOf` followed."""
    found: set[str] = set()
    if not isinstance(node, dict):
        return found
    ref = node.get("$ref")
    if isinstance(ref, str) and ref not in seen:
        seen.add(ref)
        target: Any = schema
        for part in ref.removeprefix("#/").split("/"):
            if not isinstance(target, dict) or part not in target:
                raise SchemaShapeError(f"unresolved reference {ref}")
            target = target[part]
        found |= _fields(schema, target, seen)
    found |= set(node.get("properties") or {})
    for combined in ("allOf", "anyOf", "oneOf"):
        for branch in node.get(combined) or []:
            found |= _fields(schema, branch, seen)
    return found


def request_fields(schema: dict[str, Any], path: str) -> set[str]:
    """The top-level fields of `POST path`'s JSON body."""
    try:
        body = schema["paths"][path]["post"]["requestBody"]["content"]["application/json"]["schema"]
    except (KeyError, TypeError) as exc:
        raise SchemaShapeError(f"no JSON request body for POST {path}") from exc
    fields = _fields(schema, body, set())
    if "model" not in fields:
        raise SchemaShapeError(f"the request body of POST {path} has no `model` field: not read right")
    return fields


def undecided(schema: dict[str, Any]) -> dict[str, list[str]]:
    """The fields of each path that are in neither list."""
    decided = PROVIDER_REQUEST_FIELDS | set(ROUTING_FIELDS)
    found = {path: sorted(request_fields(schema, path) - decided) for path in PATHS}
    return {path: fields for path, fields in found.items() if fields}


def _load(source: str) -> dict[str, Any]:
    if source.startswith("https://"):
        request = urllib.request.Request(source, headers={"User-Agent": "schema-check"})  # noqa: S310
        with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310 - https only, above
            loaded = json.load(answer)
    else:
        loaded = json.loads(pathlib.Path(source).read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise SchemaShapeError("the schema is not a JSON object")
    return loaded


def main(argv: list[str]) -> int:
    source = argv[0] if argv else SCHEMA_URL
    try:
        found = undecided(_load(source))
    except (OSError, ValueError, SchemaShapeError) as exc:
        print(f"cannot read the provider's request schema at {source}: {exc}", file=sys.stderr)
        return 2
    for path, fields in found.items():
        print(f"POST {path}: in neither list: {', '.join(fields)}", file=sys.stderr)
    if found:
        print(
            "Decide each in packages/core/src/tranibor_core/llm_guardrail.py (and the chart's copy): "
            "PROVIDER_REQUEST_FIELDS if it only shapes the answer, ROUTING_FIELDS if it picks a model, a "
            "route, a price or a third party.",
            file=sys.stderr,
        )
        return 1
    print("every field of the provider's request schema is decided")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
