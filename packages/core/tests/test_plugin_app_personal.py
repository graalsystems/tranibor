# SPDX-License-Identifier: Apache-2.0
"""What `plugin validate` takes of an app a member installs for themselves (S112-76, ADR 0401), and the
pure rules the press applies again (`app_personal`). The plugin is the fixture `field-desk`, made personal."""

# ruff: noqa: F811 - the fixture imported from the neighbour is redefined by the parameters that name it

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from tranibor_core.plugins import app_personal, load_directory

from .test_plugin_apps import app, block, desk, edit, refused, transition, warned, workflow  # noqa: F401


def personal(root: Path, **need: Any) -> None:
    def change(doc: dict[str, Any]) -> None:
        doc["needs"]["connectors"][0].update({"as": "person", "reads": ["list_messages"], **need})
        del doc["roles"]["office"]
        del doc["phone"]

    app(root, change)


def send(root: Path, change: Callable[[dict[str, Any]], object]) -> None:
    """The action of the fixture's `t-send`: `to` is `fields.client`, `body` is `fields.message`."""
    workflow(root, "reminder", lambda doc: change(transition(doc, "t-send")["action"]))


def arguments(action: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = action["effects"][0]["with"]["arguments"]
    return found


def test_a_personal_app_loads_with_no_warning(desk: Path) -> None:
    personal(desk)
    assert load_directory(desk).warnings == ()


@pytest.mark.parametrize(
    "key, value", [("reads", ["list_messages"]), ("unshown", {"send_message": ["a_id"]})]
)
def test_reads_and_unshown_are_for_a_person(desk: Path, key: str, value: Any) -> None:
    app(desk, lambda doc: doc["needs"]["connectors"][0].update({key: value}))
    refused(desk, key, "is for a need `as: person`")


@pytest.mark.parametrize(
    "need, words",
    [
        ({"reads": ["send_message"]}, "it is not a read"),
        ({"unshown": {"draft": ["message_id"]}}, "is not in the `operations`"),
        ({"unshown": {"send_message": ["action_key"]}}, "does not match"),
        ({"unshown": {"send_message": ["to"]}}, "does not match"),
    ],
)
def test_a_need_that_is_refused(desk: Path, need: dict[str, Any], words: str) -> None:
    personal(desk, **need)
    refused(desk, words)


def test_a_personal_app_has_one_role(desk: Path) -> None:
    personal(desk)
    app(desk, lambda doc: doc["roles"].update(office={"display": "Office"}))
    refused(desk, "has one person")


def test_a_personal_app_takes_no_phone(desk: Path) -> None:
    personal(desk)
    start = {"workflow": "request", "fields": {"number": "number"}, "when_open": "append"}
    app(desk, lambda doc: doc.update(phone={"missed_calls": start}))
    refused(desk, "takes no `phone`")


SCHEDULE = {"name": "daily", "cron": "0 8 * * mon", "title": "Daily", "workflow": "reminder"}
TRIGGER = {"name": "mail", "connector": "mailbox", "title": "{/subject}", "when_open": "append"}


@pytest.mark.parametrize("section, value", [("schedules", [SCHEDULE]), ("triggers", [TRIGGER])])
def test_a_template_that_starts_by_itself_is_refused(desk: Path, section: str, value: Any) -> None:
    personal(desk)
    manifest = "templates/field-desk/manifest.yaml"
    edit(desk, manifest, lambda doc: doc["defaults"].update({section: value}))
    refused(desk, section, "nobody is behind")


def test_with_no_start_block_nothing_can_be_read(desk: Path) -> None:
    personal(desk)
    app(desk, lambda doc: doc["screens"].pop())
    warned(desk, "no `start` block")


def _extra(value: str, argument: str = "copy_to") -> Callable[[dict[str, Any]], None]:
    def change(action: dict[str, Any]) -> None:
        action["params"]["extra"] = value
        arguments(action)[argument] = "{{ params.extra }}"

    return change


def test_an_argument_the_card_does_not_show_is_refused(desk: Path) -> None:
    personal(desk)
    app(desk, lambda doc: block(doc, "reminders/to-send")["card"].pop("date"))
    send(desk, _extra("{{ fields.due_on }}"))
    refused(desk, "sends `fields.due_on`", "neither shows nor edits")


@pytest.mark.parametrize(
    "change",
    [
        _extra("Dear {{ fields.client }}"),
        _extra("{{ outputs.message }}"),
        _extra("{{ fields.client | lower }}"),
        _extra("{{ fields.items }}"),
        lambda action: arguments(action).update(copy_to="{{ fields.client }}"),
        lambda action: arguments(action).update(copy_to=["{{ fields.client }}"]),
        lambda action: action["effects"][0].update(
            compensate={"effect": "connector.call", "with": action["effects"][0]["with"]}
        ),
    ],
    ids=["mixed", "output", "filtered", "method", "direct", "in-a-list", "compensate"],
)
def test_what_a_press_could_never_release_is_refused(
    desk: Path, change: Callable[[dict[str, Any]], object]
) -> None:
    personal(desk)
    send(desk, change)
    refused(desk, "is sent with the person's account")


def test_a_constant_and_the_platform_s_key_are_taken(desk: Path) -> None:
    personal(desk)
    send(desk, lambda action: arguments(action).update(folder="sent", action_key="{{ work_item.key }}"))
    assert not [p for p in load_directory(desk).warnings if "send_message" in p]


@pytest.mark.parametrize("value", ["{{ outputs.message }}", "re:{{ fields.client }}", "17"])
def test_an_unshown_argument_is_one_field_and_nothing_else(desk: Path, value: str) -> None:
    personal(desk, unshown={"send_message": ["message_id"]})
    send(desk, _extra(value, "message_id"))
    refused(desk, "`message_id` is not one field")


def test_an_unshown_argument_may_name_a_field_nobody_sees(desk: Path) -> None:
    personal(desk, unshown={"send_message": ["message_id"]})
    app(desk, lambda doc: block(doc, "reminders/to-send")["card"].pop("date"))
    send(desk, _extra("{{ fields.due_on }}", "message_id"))
    load_directory(desk)


# -- the rules themselves -------------------------------------------------------------------------------

BLOCK = {"card": {"title": "To {fields.to}", "text": "fields.body", "lines": [{"value": "fields.on"}]}}
CHOICE = {"edit": [{"field": "note"}]}


def test_what_a_card_shows() -> None:
    assert app_personal.shown_fields(BLOCK, CHOICE) == {"to", "body", "on", "note"}


@pytest.mark.parametrize(
    "value, field, faithful",
    [
        ("kim@client.test", "to", True),
        ("kim@client.test\neve@elsewhere.test", "to", False),
        ("first line\nsecond line", "body", True),
        ("first line\nsecond line", "note", True),
        ("abc\u202edef", "body", False),
        (None, "body", False),
        (["a"], "body", False),
        (12, "on", True),
    ],
)
def test_shown_as_it_would_leave(value: Any, field: str, faithful: bool) -> None:
    assert app_personal.faithful(value, field, BLOCK, CHOICE) is faithful


def test_arguments_that_are_not_written_one_by_one() -> None:
    effect = {"with": {"arguments": "{{ params.all }}"}}
    _shown, _hidden, problems = app_personal.read_call(effect, {}, unshown=(), platform=())
    assert problems == ["its `arguments` are not written one by one"]


def test_a_call_that_carries_a_file_is_never_released() -> None:
    """A workflow cannot write `files` (the platform does, when it resolves one): said here all the same."""
    effect = {"with": {"arguments": {}}, "files": ["attachments"]}
    _shown, _hidden, problems = app_personal.read_call(effect, {}, unshown=(), platform=())
    assert problems == ["it carries a file"]


# -- one exit -----------------------------------------------------------------------------------------------


def _effect(action: dict[str, Any], **with_: Any) -> None:
    action["effects"][0]["with"].update(with_)


@pytest.mark.parametrize(
    "change, words",
    [
        (lambda a: a["effects"].append({"effect": "tracker.update", "with": {}}), "no other effect"),
        (
            lambda a: a["effects"][0].update(compensate={"effect": "work_item.file", "with": {}}),
            "no other effect",
        ),
        (lambda a: _effect(a, connector="stray"), "`stray/send_message` is not in the `reads`"),
        (lambda a: _effect(a, operation="wipe"), "`mailbox/wipe` is not in the `reads`"),
        (lambda a: _effect(a, connector="{{ params.to }}"), "named literally"),
    ],
)
def test_a_personal_app_leaves_by_its_needs_alone(
    desk: Path, change: Callable[[dict[str, Any]], object], words: str
) -> None:
    personal(desk)
    send(desk, change)
    refused(desk, words)


def test_a_personal_app_publishes_no_output(desk: Path) -> None:
    personal(desk)
    workflow(
        desk,
        "reminder",
        lambda doc: transition(doc, "t-draft").update(publish={"message": {"to": ["project"]}}),
    )
    refused(desk, "nothing of a personal app leaves it")


def test_a_shared_need_of_a_personal_app_names_its_reads(desk: Path) -> None:
    def change(doc: dict[str, Any]) -> None:
        doc["needs"]["connectors"].append(
            {"name": "board", "server": "plugin:board/board", "reads": ["list_notes"]}
        )

    personal(desk)
    app(desk, change)
    held = load_directory(desk)
    agreed = app_personal.agreement(held.apps["field-desk"])
    assert agreed["board"] == {"as": "customer", "reads": ["list_notes"], "operations": [], "unshown": {}}


def test_what_a_later_version_asks_more_is_named() -> None:
    held = {"mailbox": {"as": "person", "reads": ["list"], "operations": [], "unshown": {}}}
    need = {"name": "mailbox", "as": "person", "reads": ["list"]}
    same = {"needs": {"connectors": [need]}}
    assert app_personal.beyond(held, same) == []
    for more, words in (
        ({**need, "reads": ["list", "read"]}, "`mailbox/read`"),
        ({**need, "operations": ["send"]}, "`mailbox/send`"),
        ({**need, "operations": ["send"], "unshown": {"send": ["message_id"]}}, "`message_id` unshown"),
        ({**need, "as": "customer"}, "as `customer`"),
    ):
        assert any(words in each for each in app_personal.beyond(held, {"needs": {"connectors": [more]}}))
    two = {"needs": {"connectors": [need, {"name": "diary", "as": "person"}]}}
    assert app_personal.beyond(held, two) == ["the connector `diary`"]
