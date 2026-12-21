"""A string enum of the API contract holds strings.

YAML reads a bare `off`, `on`, `yes` or `no` as a boolean. An enum written `[off, report, enforce]` under
`type: string` therefore declares `false`, and the generated client types say `false | "report" | "enforce"`
while the API answers `"off"`: the console and the API then disagree on the wire. The data policy's mode was
written that way (S106-02) and caught only when a page was built on the generated type.
"""

from __future__ import annotations

import pathlib
from typing import Any

import yaml

CONTRACT = pathlib.Path(__file__).resolve().parents[1] / "openapi.yaml"

#: Enums that already held a non-string value before this guard, each to be corrected by its own
#: contract change. The guard refuses any other, and refuses an entry here that is no longer needed.
KNOWN: frozenset[str] = frozenset({"/components/schemas/ContentPolicy/properties/pii/properties/mode"})


def _string_enums_with_another_type(node: Any, path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(node, dict):
        values = node.get("enum")
        if (
            node.get("type") == "string"
            and isinstance(values, list)
            and any(not isinstance(value, str) for value in values)
        ):
            found.append(path)
        for key, child in node.items():
            found.extend(_string_enums_with_another_type(child, f"{path}/{key}"))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            found.extend(_string_enums_with_another_type(child, f"{path}[{index}]"))
    return found


def test_a_string_enum_holds_only_strings() -> None:
    document = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    found = set(_string_enums_with_another_type(document))
    assert found - KNOWN == set(), (
        f'a string enum holds a value YAML read as another type (quote it: `"off"`): {sorted(found - KNOWN)}'
    )
    assert KNOWN - found == set(), f"no longer needed in KNOWN: {sorted(KNOWN - found)}"


def test_the_data_policys_mode_is_three_words() -> None:
    document = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    assert document["components"]["schemas"]["DataPolicyMode"]["enum"] == ["off", "report", "enforce"]
