# SPDX-License-Identifier: Apache-2.0
"""The nightly check of the aggregator's public request schema against the guard's lists (#3592)."""

from __future__ import annotations

import json
import pathlib
from typing import Any

import pytest
import yaml

from tools import check_provider_request_schema as check

ROOT = pathlib.Path(__file__).resolve().parents[2]

FIXTURE = pathlib.Path(__file__).with_name("fixtures") / "provider_request_schema.json"


def schema() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return loaded


def test_a_schema_whose_every_field_is_decided_passes(capsys: pytest.CaptureFixture[str]) -> None:
    assert check.undecided(schema()) == {}
    assert check.main([str(FIXTURE)]) == 0
    assert "every field" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("component", "path"),
    [("ChatRequest", "/chat/completions"), ("Base", "/responses"), ("MessagesRequest", "/messages")],
)
def test_a_field_in_neither_list_fails_it_and_is_named(
    tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str], component: str, path: str
) -> None:
    changed = schema()
    changed["components"]["schemas"][component]["properties"]["tomorrows_model_picker"] = {}
    saved = tmp_path / "schema.json"
    saved.write_text(json.dumps(changed), encoding="utf-8")
    assert check.undecided(changed) == {path: ["tomorrows_model_picker"]}
    assert check.main([str(saved)]) == 1
    assert "tomorrows_model_picker" in capsys.readouterr().err


@pytest.mark.parametrize(
    "broken",
    [
        "[]",
        "not json",
        '{"paths": {}}',
        FIXTURE.read_text(encoding="utf-8").replace('"#/components/schemas/Base"', '"#/nowhere"'),
        FIXTURE.read_text(encoding="utf-8").replace('"model"', '"name"'),
    ],
)
def test_a_schema_it_cannot_read_is_a_failure(tmp_path: pathlib.Path, broken: str) -> None:
    saved = tmp_path / "schema.json"
    saved.write_text(broken, encoding="utf-8")
    assert check.main([str(saved)]) == 2


def test_the_night_runs_it_against_the_published_schema() -> None:
    nightly = yaml.safe_load((ROOT / ".github/workflows/nightly.yml").read_text(encoding="utf-8"))
    runs = [step.get("run", "") for job in nightly["jobs"].values() for step in job["steps"]]
    assert "uv run python tools/check_provider_request_schema.py" in runs
    assert check.SCHEMA_URL == "https://openrouter.ai/openapi.json"
