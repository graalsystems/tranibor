# SPDX-License-Identifier: Apache-2.0
"""A template's schedules and triggers, as `tranibor plugin validate` reads them (S112-74)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml
from tranibor_core.plugins import Plugin, PluginError, authoring_problems, load_directory
from tranibor_core.plugins.openings import empty_keys

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins"
TEMPLATE = "templates/field-desk/manifest.yaml"
INVOICES = {"name": "invoices", "cron": "0 8 * * mon", "title": "Invoices", "workflow": "reminder"}
MAIL = {"name": "mail", "connector": "mailbox", "title": "{/subject}", "when_open": "append"}


@pytest.fixture
def desk(tmp_path: Path) -> Path:
    shutil.copytree(FIXTURES / "field-desk", tmp_path / "field-desk")
    return tmp_path / "field-desk"


def ships(root: Path, **defaults: list[dict[str, Any]]) -> Plugin:
    path = root / TEMPLATE
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["defaults"].update(defaults)
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return load_directory(root)


def test_a_template_ships_its_schedules_and_triggers(desk: Path) -> None:
    plugin = ships(desk, schedules=[INVOICES], triggers=[MAIL])
    assert not [w for w in plugin.warnings if "when_open" in w]
    assert authoring_problems(plugin) == []


@pytest.mark.parametrize(
    ("section", "entries", "said"),
    [
        ("schedules", [{**INVOICES, "workflow": "nowhere"}], "`nowhere` is not one the template ships"),
        ("triggers", [{**MAIL, "workflow": "nowhere"}], "`nowhere` is not one the template ships"),
        ("schedules", [{**INVOICES, "cron": "0 25 * * *"}], "the cron does not parse"),
        ("schedules", [{**INVOICES, "cron": "a b c d e"}], "the cron does not parse"),
        ("schedules", [{**INVOICES, "cron": "1-30/5 * * * *"}], "a step is written `*/n`"),
        ("schedules", [{**INVOICES, "cron": "0 8 * jan *"}], "only a day of the week"),
        ("schedules", [{**INVOICES, "cron": "0 8 * * 7"}], "Sunday is `0` or `sun`"),
        ("schedules", [INVOICES, {**INVOICES, "cron": "0 9 * * *"}], "two schedules are named `invoices`"),
        ("triggers", [MAIL, MAIL], "two triggers are named `mail`"),
        ("triggers", [{"name": "door", "title": "Door"}], "a public address and a secret"),
        ("triggers", [{**MAIL, "auth": "signature"}], "one project's own"),
        ("triggers", [{**MAIL, "responsible": "ada@example.org"}], "one project's own"),
        ("schedules", [{**INVOICES, "time_zone": "Mars/Base"}], "not an IANA time zone"),
    ],
)
def test_what_a_template_cannot_ship_is_refused(
    desk: Path, section: str, entries: list[dict[str, Any]], said: str
) -> None:
    with pytest.raises(PluginError) as refused:
        ships(desk, **{section: entries})
    assert any(said in problem and TEMPLATE in problem for problem in refused.value.problems), (
        refused.value.problems
    )


@pytest.mark.parametrize("cron", ["*/15 * * * *", "0 8 * * mon-fri", "30 6,18 1-5 * sun,wed", "0 0 * * 0"])
def test_a_cron_the_scheduler_reads_is_accepted(desk: Path, cron: str) -> None:
    ships(desk, schedules=[{**INVOICES, "cron": cron}])


def test_a_mail_trigger_without_when_open_is_warned_of(desk: Path) -> None:
    said = {k: v for k, v in MAIL.items() if k != "when_open"}
    assert any("`mail` says no `when_open`" in w for w in ships(desk, triggers=[said]).warnings)


@pytest.mark.parametrize(
    ("ref", "before", "after"),
    [
        (TEMPLATE, "steps: []", "steps: [{ clone: { title: When, and why } }]"),
        ("apps/field-desk.yaml", "settings:\n", "settings:\n  x-note: { title: When, and why }\n"),
        (
            "templates/field-desk/workflows/request.yaml",
            "town: { type: string, title: Town }",
            "town: { type: string, title: When, and why }",
        ),
    ],
    ids=["template", "app", "workflow"],
)
def test_a_key_with_nothing_after_it_is_told_to_its_author(
    desk: Path, ref: str, before: str, after: str
) -> None:
    path = desk / ref
    text = path.read_text(encoding="utf-8")
    assert before in text
    path.write_text(text.replace(before, after), encoding="utf-8")
    # Loading does not judge it, so a version already published stays one that installs.
    (problem,) = authoring_problems(load_directory(desk))
    assert problem.startswith(f"{ref}: the key `and why`")


def test_empty_keys_and_what_was_meant() -> None:
    assert empty_keys("a: null\nb: ~\nc: ''\nd: []\ne: {}\nf: |\n  x\n") == []
    assert empty_keys("form: { title: When, and why }") == ["`and why` (line 1)"]
    assert empty_keys("a:\n  null: 1\n") == ["`null` (line 2)"]
    assert empty_keys("a: &x { b: 1 }\nc: *x\nd:\n") == ["`d` (line 3)"]
    assert empty_keys("a: [unclosed") == []
