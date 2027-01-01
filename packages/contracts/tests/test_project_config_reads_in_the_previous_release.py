# SPDX-License-Identifier: Apache-2.0
"""A project that chose nothing new is stored as the previous release reads it.

`ProjectConfig` forbids a key it does not know, and a project's whole configuration is written again each time
one setting is saved. A new section written with its defaults therefore makes every project saved since an
upgrade unreadable by the release before: by a replica not replaced yet, and after a rollback.

`fixtures/published/project.v0.34.12.schema.json` is the schema 0.34.12 published, unchanged. When a
release adds a section that a project which did not choose it still writes, these tests turn red: leave the
section out while it is the default (`exclude_if`), or record the break and move the fixture to the release
before.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from tranibor_contracts import schemas_dir
from tranibor_contracts.project import ProjectConfig

PREVIOUS = Path(__file__).parent / "fixtures" / "published" / "project.v0.34.12.schema.json"
MINIMAL: dict[str, Any] = {"slug": "demo", "org": "acme"}
#: One of each entry a project may hold several of, without what was added to them since 0.34.12.
FULL: dict[str, Any] = {
    **MINIMAL,
    "schedules": [{"name": "weekly", "cron": "0 6 * * 1", "title": "Weekly review"}],
    "triggers": [{"name": "form", "title": "A request"}],
}


def _stored(config: dict[str, Any]) -> dict[str, Any]:
    """What the API stores: `updateProject` and the creation of a project dump the configuration this way."""
    return ProjectConfig.model_validate(config).model_dump(mode="json", exclude_none=True)


def _refusals(document: dict[str, Any]) -> list[str]:
    schema = json.loads(PREVIOUS.read_text(encoding="utf-8"))
    return [error.message for error in jsonschema.Draft202012Validator(schema).iter_errors(document)]


@pytest.mark.parametrize("config", [MINIMAL, FULL], ids=["minimal", "full"])
def test_a_project_that_chose_nothing_new_is_read_by_the_previous_release(config: dict[str, Any]) -> None:
    assert _refusals(_stored(config)) == []


def test_the_published_example_is_read_by_the_previous_release() -> None:
    example = json.loads((schemas_dir() / "examples" / "project.example.json").read_text(encoding="utf-8"))
    example.pop("responsibility", None)
    assert _refusals(_stored(example)) == []


@pytest.mark.parametrize("sent", [{}, {"rule": "tech_lead"}, {"accept_within_hours": 24}])
def test_the_default_rule_is_not_stored_even_when_it_is_sent(sent: dict[str, Any]) -> None:
    assert _refusals(_stored({**MINIMAL, "responsibility": sent})) == []


@pytest.mark.parametrize(
    "chosen",
    [
        {"tech_lead": "ada@example.org"},
        {"rule": "maintainers_in_turn"},
        {"accept_within_hours": 48},
        {"standing_acceptance": "none"},
    ],
)
def test_a_rule_the_project_chose_is_stored_and_read_back(chosen: dict[str, Any]) -> None:
    stored = _stored({**MINIMAL, "responsibility": chosen})
    assert {name: stored["responsibility"][name] for name in chosen} == chosen
    assert _stored(stored) == stored
    assert _refusals(stored), (
        "the guard is not vacuous: the previous release refuses the key it does not know"
    )
