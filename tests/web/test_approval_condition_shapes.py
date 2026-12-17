"""S56-07: what the console's form writes as an approval condition asks a person when its sentence says so.

The form (`apps/web/src/lib/approval-condition.ts`) writes a JSON Schema from "amount is at least 1000".
`apps/web/tests/approval-condition-lib.test.ts` holds the form to `approval-conditions.json`; this test plays
the same schemas on the evaluator the broker runs (`tranibor_core.argument_grants`), where a mistake would
let a call through without a person (ADR 0250).
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

import pytest
from tranibor_core.argument_grants import condition_error, condition_match, interpolate

ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "apps" / "web" / "tests" / "fixtures" / "approval-conditions.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_evaluator_reads_the_condition_as_the_form_says_it(case: dict[str, Any]) -> None:
    assert condition_error(case["schema"]) is None
    schema = interpolate(case["schema"], "billing")
    for call in case["asks"]:
        assert condition_match(schema, call) is not None, f"{call} asks nobody"
    for call in case["free"]:
        assert condition_match(schema, call) is None, f"{call} asks a person"


def test_every_shape_but_given_asks_a_person_when_the_argument_is_left_out() -> None:
    """ADR 0250 §2: in doubt, a person."""
    for case in CASES:
        if any(rule["test"] == "given" for rule in case["condition"]["rules"]):
            continue
        assert condition_match(case["schema"], {}) is not None, case["name"]
