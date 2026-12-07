"""The desktop app's fake CLI replays fixtures (S89-48, ADR 0243 section 6): they must be documents of
`local-status.schema.json`, and the app's own reading of that schema must not drift from it."""

from __future__ import annotations

import json
import re
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "packages/contracts/schemas/local-status.schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
TAURI = ROOT / "apps/desktop/src-tauri"
FIXTURES = sorted((TAURI / "tests/fixtures").glob("*.json"))

#: Each struct of `src/status.rs` and the definition of the schema it reads (None: the document itself).
STRUCTS = {
    "LocalStatus": None,
    "Stack": "stack",
    "Service": "service",
    "Runner": "runner",
    "Relay": "relay",
    "Pairing": "pairing",
    "Backups": "backups",
    "Check": "check",
}


def test_there_are_fixtures() -> None:
    assert len(FIXTURES) >= 8


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_a_fixture_is_a_document_of_the_schema(path: Path) -> None:
    document = json.loads(path.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.FormatChecker()).validate(document)


def _fields(struct: str) -> set[str]:
    source = (TAURI / "src/status.rs").read_text(encoding="utf-8")
    body = re.search(rf"pub struct {struct} \{{(.*?)\n\}}", source, re.S)
    assert body, struct
    return set(re.findall(r"pub (\w+):", body.group(1)))


@pytest.mark.parametrize("struct", sorted(STRUCTS))
def test_the_apps_structs_hold_exactly_the_schemas_properties(struct: str) -> None:
    definition = SCHEMA if STRUCTS[struct] is None else SCHEMA["$defs"][STRUCTS[struct]]
    assert _fields(struct) == set(definition["properties"]), struct


def _variants(enum: str) -> set[str]:
    source = (TAURI / "src/status.rs").read_text(encoding="utf-8")
    body = re.search(rf"pub enum {enum} \{{(.*?)\n\}}", source, re.S)
    assert body, enum
    return {
        re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
        for name in re.findall(r"^\s+(\w+),", body.group(1), re.M)
    }


def test_the_apps_states_are_the_schemas() -> None:
    assert _variants("StackState") == set(SCHEMA["$defs"]["stack"]["properties"]["state"]["enum"])
    assert _variants("RunnerState") == set(SCHEMA["$defs"]["runner"]["properties"]["state"]["enum"])
