# SPDX-License-Identifier: Apache-2.0
"""The suites parse a YAML text once per process (`tranibor_testkit.kept_yaml`), and share nothing by it."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from tranibor_core.dsl.yamlsource import load_yaml, locate


def test_a_text_is_parsed_once_and_each_caller_has_its_own_copy(monkeypatch: pytest.MonkeyPatch) -> None:
    parsed: list[Any] = []
    original = yaml.SafeLoader.get_single_data
    monkeypatch.setattr(yaml.SafeLoader, "get_single_data", lambda self: parsed.append(1) or original(self))
    text = "kept_yaml_probe: [1, 2]\n"
    first = yaml.safe_load(text)
    first["kept_yaml_probe"].append(3)
    assert yaml.safe_load(text) == {"kept_yaml_probe": [1, 2]}
    assert len(parsed) == 1, "the suites parse the same text again: they are slow again"


def test_the_positions_of_a_workflow_are_kept_with_it() -> None:
    text = "kept_yaml_probe:\n  steps:\n    - name: a\n"
    for document in (load_yaml(text), load_yaml(text)):
        assert locate(document, ["kept_yaml_probe", "steps", 0, "name"]) == (3, 7)
    assert type(yaml.safe_load(text)) is dict, "each loader has its own answer"


def test_a_text_that_does_not_parse_says_so_each_time() -> None:
    for _ in range(2):
        with pytest.raises(yaml.YAMLError):
            yaml.safe_load("kept_yaml_probe: [")
