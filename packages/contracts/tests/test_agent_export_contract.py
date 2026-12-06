# SPDX-License-Identifier: Apache-2.0
"""S90-09: the export of an agent's definition is a contract before it is served (ADR 0249).

`agent-export.schema.json` holds every section ADR 0249 §2 names. A document that leaves one out, invents
an autonomy level, gives a reason the contract does not list for what an agent is not offered, or declares a
tool's policy outside the three the platform enforces, is refused by the schema, so an implementation cannot
drop a section without the contract changing first.
"""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator

SECTIONS = ("identity", "purpose", "model", "can", "cannot", "reads", "bounds", "release", "autonomy")


def _validator() -> Draft202012Validator:
    schema = contracts.load_schema("agent-export.schema.json")
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


def _example() -> dict[str, Any]:
    path = contracts.schemas_dir() / "examples" / "agent-export.example.json"
    loaded: dict[str, Any] = json.loads(path.read_text("utf-8"))
    return loaded


def _errors(document: dict[str, Any]) -> list[str]:
    return [error.message for error in _validator().iter_errors(document)]


def test_the_example_validates() -> None:
    assert _errors(_example()) == []


@pytest.mark.parametrize("section", SECTIONS)
def test_a_document_without_a_section_is_refused(section: str) -> None:
    document = _example()
    del document[section]
    assert _errors(document), f"an export without `{section}` must be refused"


def test_the_autonomy_level_is_one_of_four() -> None:
    document = _example()
    document["autonomy"]["level"] = 4
    assert _errors(document)


def test_a_reason_for_what_is_not_offered_is_one_of_the_contracts() -> None:
    document = _example()
    document["cannot"][0]["reason"] = "the author said so"
    assert _errors(document)


def test_a_tool_policy_is_one_the_platform_enforces() -> None:
    document = _example()
    tool = copy.deepcopy(document["can"][1])
    tool["policy"] = "advisory"
    document["can"].append(tool)
    assert _errors(document)


def test_no_section_accepts_a_declared_forbidden_list() -> None:
    """`cannot` is computed (ADR 0249 §2): a declared `forbidden_tools` has no place in the document."""
    document = _example()
    document["forbidden_tools"] = ["delete_user"]
    assert _errors(document)
