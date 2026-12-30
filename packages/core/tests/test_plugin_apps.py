# SPDX-License-Identifier: Apache-2.0
"""Apps a plugin ships (ADR 0391, S112-20): the loader reads them with their workflows.

Each refusal is made by editing the fixture plugin `field-desk`, and names the file, the place and the
value."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import shutil
import struct
import tarfile
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from tranibor_core.plugins import Plugin, PluginError, app_cards, load_directory, pack
from tranibor_core.plugins.apps import AppFileError, read_page

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins"
APP = "apps/field-desk.yaml"
PAGE = "apps/field-desk/new-quote.html"
ICON = "apps/field-desk/icon.png"
WORKFLOWS = "templates/field-desk/workflows"


@pytest.fixture
def desk(tmp_path: Path) -> Path:
    shutil.copytree(FIXTURES / "field-desk", tmp_path / "field-desk")
    return tmp_path / "field-desk"


def edit(root: Path, ref: str, change: Callable[[dict[str, Any]], object]) -> None:
    path = root / ref
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(doc)
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def app(root: Path, change: Callable[[dict[str, Any]], object]) -> None:
    edit(root, APP, change)


def workflow(root: Path, name: str, change: Callable[[dict[str, Any]], object]) -> None:
    edit(root, f"{WORKFLOWS}/{name}.yaml", change)


def screen(doc: dict[str, Any], name: str) -> dict[str, Any]:
    return next(s for s in doc["screens"] if s["id"] == name)


def block(doc: dict[str, Any], where: str) -> dict[str, Any]:
    screen_id, block_id = where.split("/")
    return next(b for b in screen(doc, screen_id)["blocks"] if b["id"] == block_id)


def transition(doc: dict[str, Any], key: str) -> dict[str, Any]:
    return next(t for t in doc["transitions"] if t["id"] == key)


def refused(root: Path, *words: str) -> list[str]:
    with pytest.raises(PluginError) as raised:
        load_directory(root)
    problems = raised.value.problems
    assert any(all(word in p for word in words) for p in problems), "\n".join(problems)
    return problems


def warned(root: Path, *words: str) -> None:
    warnings = load_directory(root).warnings
    assert any(all(word in w for word in words) for w in warnings), "\n".join(warnings)


# -- what loads -----------------------------------------------------------------------------------------


def test_the_fixture_loads_with_its_app_and_nothing_to_warn_about(desk: Path) -> None:
    plugin = load_directory(desk)
    assert list(plugin.apps) == ["field-desk"]
    assert plugin.warnings == ()
    assert {APP, PAGE, ICON} <= set(plugin.files)


def test_an_app_s_files_are_packed_and_digested(desk: Path, tmp_path: Path) -> None:
    before = load_directory(desk).digest
    page = desk / PAGE
    page.write_bytes(page.read_bytes().replace(b"Ready.", b"Ready!"))
    after_page = load_directory(desk).digest
    assert after_page != before
    icon = desk / ICON
    icon.write_bytes(icon.read_bytes() + b"x")
    assert load_directory(desk).digest != after_page
    pack(desk, tmp_path / "desk.tar.gz")
    with tarfile.open(tmp_path / "desk.tar.gz") as tar:
        assert {APP, PAGE, ICON} <= set(tar.getnames())


def test_a_plugin_without_apps_loads_as_before() -> None:
    plugin = load_directory(FIXTURES / "desk")
    assert plugin.apps == {}
    assert plugin.warnings == ()
    positional = Plugin(plugin.root, plugin.manifest, plugin.digest)
    assert positional.apps == {}


# -- the schema, the file -------------------------------------------------------------------------------


def test_the_schema_comes_first(desk: Path) -> None:
    app(desk, lambda d: d.update(colour="red"))
    refused(desk, APP, "colour")


def test_two_apps_of_one_name(desk: Path) -> None:
    shutil.copy(desk / APP, desk / "apps/again.yaml")
    edit(desk, "plugin.yaml", lambda d: d["contents"]["apps"].append("apps/again.yaml"))
    refused(desk, "apps/again.yaml", "`field-desk` is shipped twice")


def multiplying_aliases() -> str:
    """Nine lines that write out to a thousand million values."""
    lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x, x]"]
    lines += [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 10)}]" for i in range(1, 9)]
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize(
    "text",
    [
        multiplying_aliases(),
        "a: &a {<<: *a}\n",
        "a: " + "[" * 5000 + "]" * 5000 + "\n",
        "x" * (300 * 1024),
    ],
    ids=["aliases-that-multiply", "an-alias-of-itself", "too-deep", "too-large"],
)
def test_a_hostile_file_is_refused_before_it_is_built(desk: Path, text: str) -> None:
    (desk / APP).write_text(text, encoding="utf-8")
    refused(desk, APP)


def test_a_value_that_is_not_json_is_refused(desk: Path) -> None:
    path = desk / APP
    path.write_text(path.read_text().replace("display: Field desk", "display: 2026-01-01"))
    refused(desk, APP, "metadata/display", "quote it")


# -- point 3: what an app names exists ------------------------------------------------------------------

REFUSALS: dict[str, tuple[Callable[[dict[str, Any]], object], tuple[str, ...]]] = {
    "template": (lambda d: d.update(template="nope"), ("template", "`nope`")),
    "source workflow": (
        lambda d: block(d, "today/due")["source"].update(workflow="nope"),
        ("screens/today/blocks/due", "`nope` is not a workflow"),
    ),
    "source state": (
        lambda d: block(d, "today/due")["source"].update(states=["nope"]),
        ("screens/today/blocks/due", "`nope` is not a state"),
    ),
    "badge state": (
        lambda d: block(d, "today/requests")["card"].update(badges=[{"state": "nope", "label": "No"}]),
        ("screens/today/blocks/requests", "`nope` is not a state"),
    ),
    "start workflow": (
        lambda d: block(d, "new-quote/dictate")["start"].update(workflow="nope"),
        ("screens/new-quote/blocks/dictate", "`nope` is not a workflow"),
    ),
    "field of a card": (
        lambda d: block(d, "today/requests")["card"].update(text="fields.nope"),
        ("screens/today/blocks/requests/card/text", "`fields.nope`"),
    ),
    "field in a phrase": (
        lambda d: block(d, "today/requests")["card"].update(title="{fields.nope} calls"),
        ("screens/today/blocks/requests/card/title", "`fields.nope`"),
    ),
    "not a reference": (
        lambda d: block(d, "today/requests")["card"].update(title="{name | upper}"),
        ("screens/today/blocks/requests/card/title", "`name | upper`"),
    ),
    "output": (
        lambda d: block(d, "reminders/to-send")["card"].update(documents=["nope"]),
        ("screens/reminders/blocks/to-send", "`nope`", "output"),
    ),
    "value of an edit": (
        lambda d: block(d, "reminders/to-send")["choices"][0]["edit"][0].update({"from": "outputs.nope"}),
        ("choices/send/edit/message", "`outputs.nope`"),
    ),
    "a value of the words a message starts from": (
        lambda d: block(d, "reminders/to-send")["choices"][0]["edit"][0].update(write="Hello {fields.nope}"),
        ("choices/send/edit/message", "`nope`"),
    ),
    "two braces in the words a message starts from": (
        lambda d: block(d, "reminders/to-send")["choices"][0]["edit"][0].update(
            write="Hello {{ fields.client }}"
        ),
        ("choices/send/edit/message", "one brace"),
    ),
    "a value and words for one field": (
        lambda d: block(d, "reminders/to-send")["choices"][0]["edit"][0].update(
            {"from": "fields.client", "write": "Hello"}
        ),
        ("choices/send/edit/message", "keep one"),
    ),
    "words nobody would read": (
        lambda d: (
            block(d, "reminders/to-send")["choices"][0]["edit"][0].pop("from", None),
            block(d, "reminders/to-send")["choices"][0]["edit"][0].update(write="Hello {fields.client}"),
            block(d, "reminders/to-send").update(all_at_once=True),
        ),
        ("choices/send/edit/message", "`all_at_once`"),
    ),
    "a title without its braces": (
        lambda d: block(d, "today/requests")["card"].update(subtitle="fields.name"),
        ("card/subtitle", "write `{fields.name}`"),
    ),
    "condition without its value": (
        lambda d: block(d, "today/requests")["source"].update(
            where=[{"field": "fields.town", "is": "equals"}]
        ),
        ("screens/today/blocks/requests/source/where/0", "`fields.town`"),
    ),
    "sum": (
        lambda d: block(d, "today/due")["value"].pop("sum"),
        ("screens/today/blocks/due/value", "`sum`"),
    ),
    "unknown transition": (
        lambda d: block(d, "reminders/to-send")["choices"][0].update(transition="t-nope"),
        ("screens/reminders/blocks/to-send/choices/send", "`t-nope`"),
    ),
    "transition of nobody": (
        lambda d: block(d, "reminders/to-send")["choices"][0].update(transition="t-send"),
        ("choices/send", "`t-send`", "human"),
    ),
    "transition from another state": (
        lambda d: block(d, "reminders/to-send")["source"].update(states=["sent"]),
        ("choices/send", "`t-approve` leaves `drafted`"),
    ),
    "edit outside the form": (
        lambda d: block(d, "reminders/to-send")["choices"][0]["edit"].append({"field": "client"}),
        ("choices/send/edit/client", "`client` is not a field of the form"),
    ),
    "a choice no role can take": (
        lambda d: screen(d, "reminders").update(roles=["office"]),
        ("choices/send", "`owner`", "nobody could take it"),
    ),
    "answers_for": (
        lambda d: d["roles"]["office"].update(answers_for=["nobody"]),
        ("roles/office/answers_for", "`nobody`"),
    ),
    "opens": (
        lambda d: block(d, "today/due").update(opens="nope"),
        ("screens/today/blocks/due/opens", "`nope` is not a screen"),
    ),
    "screen twice": (
        lambda d: screen(d, "new-quote").update(id="today"),
        ("screens/today", "`today` is used twice"),
    ),
    "block twice": (
        lambda d: block(d, "today/requests").update(id="due"),
        ("screens/today/blocks/due", "`due` is used twice"),
    ),
    "screen of no role": (
        lambda d: screen(d, "today").update(roles=["nope"]),
        ("screens/today/roles", "`nope`"),
    ),
    "a role with no tab": (
        lambda d: [s.update(roles=["owner"]) for s in d["screens"]],
        ("roles/office", "no tab"),
    ),
    "conversation": (
        lambda d: screen(d, "today")["blocks"].append(
            {"id": "ask", "type": "conversation", "assistant": "nope"}
        ),
        ("screens/today/blocks/ask", "`nope` is not an assistant"),
    ),
    "setting in a text": (
        lambda d: screen(d, "today")["blocks"].append(
            {"id": "hi", "type": "text", "text": "{settings.nope}"}
        ),
        ("screens/today/blocks/hi", "`{settings.nope}`"),
    ),
    "phone workflow": (
        lambda d: d["phone"]["messages"].update(workflow="nope"),
        ("phone/messages/workflow", "`nope`"),
    ),
    "phone field": (
        lambda d: d["phone"]["messages"]["fields"].update(nope="text"),
        ("phone/messages/fields/nope", "`nope`"),
    ),
    "phone leaves out a required input": (
        lambda d: d["phone"]["missed_calls"].update(fields={"name": "name"}),
        ("phone/missed_calls/fields", "requires `number`"),
    ),
    "connector of neither kind": (
        lambda d: d["needs"]["connectors"][0].pop("server"),
        ("needs/connectors/mailbox", "`server` or a `profile`"),
    ),
    # -- point 4: what would fail at the first tap
    "required of the form": (
        lambda d: block(d, "reminders/to-send")["choices"][0].pop("edit"),
        ("choices/send", "requires `message`"),
    ),
    "required input not asked": (
        lambda d: block(d, "new-quote/dictate")["start"].update(fields=["notes"]),
        ("screens/new-quote/blocks/dictate", "requires `client`"),
    ),
    "asked but not an input": (
        lambda d: block(d, "new-quote/dictate")["start"].update(fields=["client", "nope"]),
        ("screens/new-quote/blocks/dictate", "`nope` is not an input"),
    ),
    "title of a value not entered": (
        lambda d: block(d, "new-quote/dictate")["start"].update(title="Quote {outputs.quote}"),
        ("screens/new-quote/blocks/dictate/start/title", "`{outputs.quote}`"),
    ),
}


@pytest.mark.parametrize("name", REFUSALS)
def test_an_app_that_cannot_work_is_refused(desk: Path, name: str) -> None:
    change, words = REFUSALS[name]
    app(desk, change)
    refused(desk, APP, *words)


def test_a_form_default_stands_for_an_edit(desk: Path) -> None:
    app(desk, lambda d: block(d, "reminders/to-send")["choices"][0].pop("edit"))
    workflow(
        desk,
        "reminder",
        lambda d: transition(d, "t-approve")["task"]["form"]["properties"]["message"].update(default="Hello"),
    )
    load_directory(desk)


def test_an_attestation_cannot_be_given_in_an_app(desk: Path) -> None:
    workflow(desk, "reminder", lambda d: transition(d, "t-approve")["task"].update(attest="I did it"))
    refused(desk, "choices/send", "`t-approve`", "attest")


def test_a_workflow_without_inputs_has_no_field(desk: Path) -> None:
    workflow(desk, "request", lambda d: d["metadata"].pop("inputs"))
    refused(desk, "screens/today/blocks/requests", "declares no `metadata.inputs`")


@pytest.mark.parametrize(
    ("change", "word"),
    [
        (lambda m: m.pop("attachments"), "`jpeg` and `png`"),
        (lambda m: m["attachments"].update(accept=["jpeg"]), "`jpeg` and `png`"),
        (lambda m: m["attachments"].update(max=4), "4 files at most"),
        (lambda m: m["attachments"].update(min=6), "fewer than 6"),
    ],
)
def test_photos_the_workflow_would_not_take(
    desk: Path, change: Callable[[dict[str, Any]], object], word: str
) -> None:
    def alter(doc: dict[str, Any]) -> None:
        change(doc["metadata"])
        transition(doc, "t-draft").pop("inputs")

    workflow(desk, "quote", alter)
    refused(desk, "screens/new-quote/blocks/dictate", "`photos: 5`", word)


def test_a_workflow_of_the_template_that_is_invalid(desk: Path) -> None:
    workflow(desk, "request", lambda d: transition(d, "t-handle").update(to="nope"))
    refused(desk, APP, "workflows/request.yaml", "nope")


def test_a_workflow_outside_the_template_is_not_read(desk: Path) -> None:
    edit(
        desk,
        "templates/field-desk/manifest.yaml",
        lambda d: d["defaults"].update(workflows=["../../plugin.yaml"]),
    )
    refused(desk, APP, "plugin.yaml", "outside the template's folder")


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(metadata="field-desk"),
        lambda d: d.update(defaults="x"),
        lambda d: d["defaults"].update(workflows=5),
    ],
    ids=["metadata", "defaults", "workflows"],
)
def test_a_malformed_template_is_a_problem_not_a_crash(
    desk: Path, change: Callable[[dict[str, Any]], object]
) -> None:
    edit(desk, "templates/field-desk/manifest.yaml", change)
    refused(desk, "templates/field-desk/manifest.yaml")


@pytest.mark.parametrize(
    "spec", ["words", {"mcp_servers": 5}, {"mcp_servers": [{"connector": "mailbox", "tools": 5}]}]
)
def test_a_malformed_agent_does_not_crash_the_apps(desk: Path, spec: Any) -> None:
    agent = {
        "catalogue": {"version": 1, "role": "brief", "summary": "Writes."},
        "agent": {"slug": "writer", "display_name": "Writer", "spec": spec},
    }
    (desk / "agents").mkdir()
    (desk / "agents/writer.yaml").write_text(yaml.safe_dump(agent))
    edit(desk, "plugin.yaml", lambda d: d["contents"].update(agents=["agents/writer.yaml"]))
    if isinstance(spec, str):
        refused(desk, "agents/writer.yaml", "agent.spec")
    else:
        load_directory(desk)  # the API checks an agent's spec when it installs it


def test_a_human_actor_no_role_answers_is_warned(desk: Path) -> None:
    def add(doc: dict[str, Any]) -> None:
        doc["actors"]["accounts"] = {"type": "human", "group": "accounts"}
        doc["transitions"].append({"id": "t-check", "from": "drafted", "to": "dropped", "by": "accounts"})

    workflow(desk, "reminder", add)
    warned(desk, "screens/reminders/blocks/to-send", "`accounts`", "console")


# -- point 6: the keys of each type ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("where", "key", "value", "taker"),
    [
        ("today/due", "card", {"title": "x"}, "`decisions`, `list`"),
        ("today/requests", "choices", [{"id": "a", "label": "A", "transition": "t-handle"}], "`decisions`"),
        ("today/requests", "all_at_once", True, "`decisions`"),
        ("reminders/to-send", "opens", "today", "`agenda`, `list`, `total`"),
        ("today/requests", "date", "fields.name", "`agenda`"),
        ("today/requests", "text", "words", "`text`"),
        ("new-quote/dictate", "source", {"workflow": "quote"}, "`total`"),
        ("today/due", "assistant", "helper", "`conversation`"),
        ("today/due", "start", {"workflow": "quote", "label": "Go"}, "`start`"),
    ],
)
def test_a_key_of_another_type(desk: Path, where: str, key: str, value: Any, taker: str) -> None:
    app(desk, lambda d: block(d, where).update({key: value}))
    screen_id, block_id = where.split("/")
    refused(desk, f"screens/{screen_id}/blocks/{block_id}", f"`{key}` is not taken", taker)


def test_a_block_without_what_it_needs(desk: Path) -> None:
    app(desk, lambda d: block(d, "today/requests").pop("card"))
    refused(desk, "screens/today/blocks/requests", "needs `card`")


# -- point 5: what leaves --------------------------------------------------------------------------------


def test_what_leaves_with_no_decision_before_it(desk: Path) -> None:
    def add(doc: dict[str, Any]) -> None:
        doc["states"]["queued"] = {"display": "Queued"}
        transition(doc, "t-send")["from"] = "queued"
        doc["transitions"].append({"id": "t-queue", "from": "approved", "to": "queued", "by": "platform"})

    workflow(desk, "reminder", add)
    refused(desk, "transitions/t-send", "`mailbox/send_message`", "`queued`")


def test_what_leaves_with_an_approval_of_its_own(desk: Path) -> None:
    workflow(
        desk,
        "reminder",
        lambda d: transition(d, "t-send")["action"].update(approval={"approvers": [{"role": "approver"}]}),
    )
    refused(desk, "transitions/t-send", "`mailbox/send_message`", "`approval`")


@pytest.mark.parametrize("entry", ["send_message", "send_*", "*", {"name": "send_message"}])
def test_what_leaves_is_no_agent_s_tool(desk: Path, entry: Any) -> None:
    agent = {
        "catalogue": {"version": 1, "role": "brief", "summary": "Writes."},
        "agent": {
            "slug": "writer",
            "display_name": "Writer",
            "spec": {"mcp_servers": [{"connector": "mailbox", "tools": [entry]}]},
        },
    }
    (desk / "agents").mkdir()
    (desk / "agents/writer.yaml").write_text(yaml.safe_dump(agent))
    edit(desk, "plugin.yaml", lambda d: d["contents"].update(agents=["agents/writer.yaml"]))
    refused(desk, "needs/connectors/mailbox", "`writer`", "`send_message`")


@pytest.mark.parametrize(
    ("change", "way"),
    [
        (
            lambda d: transition(d, "t-send").update(
                on_fail={"to": "approved", "max_attempts": 2, "escalate_to": "drafted"}
            ),
            "after a failed `t-send`",
        ),
        (
            lambda d: transition(d, "t-send")["on_fail"].update(escalate_to="approved"),
            "when `t-send` escalates",
        ),
        (
            lambda d: d.update(defaults={"from_any_agent_state": {"on_timeout": "approved"}}),
            "`defaults.from_any_agent_state.on_timeout`",
        ),
        (
            lambda d: d["transitions"].append(
                {"id": "t-auto", "from": "new", "to": "approved", "by": "writer"}
            ),
            "after `t-auto` (by `writer`)",
        ),
        (
            lambda d: transition(d, "t-drop").update(on_reject="approved"),
            "when `t-drop` is rejected",
        ),
    ],
)
def test_another_way_in_is_warned(desk: Path, change: Callable[[dict[str, Any]], object], way: str) -> None:
    workflow(desk, "reminder", change)
    warned(desk, "transitions/t-send", way, "waits for your approval", "back to `drafted`")


def test_what_is_sent_and_not_shown_is_warned(desk: Path) -> None:
    def add(doc: dict[str, Any]) -> None:
        doc["metadata"]["inputs"]["properties"]["address"] = {"type": "string"}
        transition(doc, "t-send")["action"]["params"]["to"] = "{{ fields.address }}"

    workflow(desk, "reminder", add)
    warned(desk, "transitions/t-send", "`fields.address`", "`t-approve`", "does not show")


def test_a_phone_message_is_held_to_the_same_rules(desk: Path) -> None:
    def add(doc: dict[str, Any]) -> None:
        send = transition(doc, "t-send")
        send["action"]["effects"] = [
            {"effect": "phone.message", "with": {"to": "x", "text": "{{ params.body }}"}}
        ]
        send["from"] = "new"

    workflow(desk, "reminder", add)
    refused(desk, "transitions/t-send", "`phone.message`", "`new`")
    app(desk, lambda d: d["phone"].update(sends=False))
    refused(desk, "phone/sends", "`phone.message`")


def test_an_operation_no_workflow_calls_is_warned(desk: Path) -> None:
    app(desk, lambda d: d["needs"]["connectors"][0].update(operations=["send_mesage"]))
    warned(desk, "needs/connectors/mailbox", "`send_mesage`")


def test_a_sending_operation_the_app_does_not_declare_is_warned(desk: Path) -> None:
    app(desk, lambda d: d.pop("needs"))
    warned(desk, "needs/connectors", "`t-send`", "`send_message` of `mailbox`", "waits for your approval")

    # An action with an approval of its own is meant for the console: nothing to say.
    def own(doc: dict[str, Any]) -> None:
        transition(doc, "t-send")["action"]["approval"] = {"approvers": [{"group": "owner"}]}

    workflow(desk, "reminder", own)
    assert not [w for w in load_directory(desk).warnings if "needs/connectors" in w]


# -- point 8: the icon -----------------------------------------------------------------------------------


def png(width: int, height: int) -> bytes:
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + header
        + struct.pack(">I", zlib.crc32(header))
    )


@pytest.mark.parametrize(
    ("data", "word"),
    [
        (b"GIF89a" + b"\0" * 40, "not a PNG"),
        (png(512, 600), "512x600"),
        (png(256, 256), "256x256"),
        (png(512, 512) + b"\0" * (512 * 1024), "larger than 512 KiB"),
    ],
    ids=["not-a-png", "not-square", "small", "large"],
)
def test_an_icon_that_will_not_do(desk: Path, data: bytes, word: str) -> None:
    (desk / ICON).write_bytes(data)
    refused(desk, "metadata/icon", ICON, word)


def test_a_missing_icon(desk: Path) -> None:
    (desk / ICON).unlink()
    refused(desk, ICON, "missing")


# -- point 7: the page -----------------------------------------------------------------------------------

PAGES: dict[str, tuple[str, str]] = {
    "foreign script": ('<SCRIPT SRC="https://example.org/a.js"></SCRIPT>', "comes from `/libs/"),
    "script out of libs": ('<script src="/libs/../api/x"></script>', "comes from `/libs/"),
    "second src": ('<script src="/libs/a.js" src="//example.org/a.js"></script>', "comes from `/libs/"),
    "inline handler": ('<button ONCLICK="go()">Go</button>', "`onclick`"),
    "handler on an svg": ('<svg><circle onload="go()"/></svg>', "`onload`"),
    "handler after a slash": ("<img/onerror=go()>", "`onerror`"),
    "javascript": ('<a href="JavaScript:go()">x</a>', "`javascript:`"),
    "javascript with entities": ('<a href="&#106;avascript&colon;go()">x</a>', "`javascript:`"),
    "javascript with a tab": ('<a href="jav&#x09;ascript:go()">x</a>', "`javascript:`"),
    "javascript with a line end": ('<a href="java\nscript:go()">x</a>', "`javascript:`"),
    "javascript after a control": ('<a href="&#1; javascript:go()">x</a>', "`javascript:`"),
    "javascript in mathml": ('<math><mi xlink:href="javascript:go()">x</mi></math>', "`javascript:`"),
    "javascript in an animation": (
        '<svg><set attributeName="href" to="javascript:go()"/></svg>',
        "`javascript:`",
    ),
    "base": ('<BASE href="/">', "`<base>`"),
    "iframe": ('<iframe srcdoc="&lt;script>go()&lt;/script>"></iframe>', "`<iframe>`"),
    "srcdoc": ('<div srcdoc="x"></div>', "`srcdoc`"),
    "unclosed iframe": ("<IfRaMe src=x", "`<iframe>`"),
    "object": ('<object data="x">', "`<object>`"),
    "embed": ("<embed/src=x>", "`<embed>`"),
    "link": ('<link rel="preload" href="/x">', "`<link>`"),
    "http-equiv": ('<META HTTP-EQUIV="refresh" content="0;url=/x">', "`<meta http-equiv>`"),
    "form action": ('<form action="/x"></form>', "`action`"),
    "button action": ('<button formaction="/x">x</button>', "`formaction`"),
    "foreign image": ('<img src="HTTPS://example.org/x.png">', "another host"),
    "foreign by two slashes": ('<img src=" \\\\example.org/x.png">', "another host"),
    "foreign in a srcset": ('<img srcset="/a.png 1x, //example.org/b.png 2x">', "another host"),
    "hidden by an abrupt comment": ("<!--><img src=x onerror=go()>-->", "comment"),
    "hidden by a bang comment": ("<!-- --!><p>x</p> -->", "comment"),
    "hidden by a cdata": ("<![CDATA[><img src=x onerror=go()>]]>", "`<![`"),
    "hidden in an svg style": ("<svg><style><img src=x onerror=go()></style></svg>", "holds markup"),
    "hidden in an svg title": ("<svg><title><img src=x onerror=go()></title></svg>", "holds markup"),
    "hidden in noscript": ('<noscript><p title="</noscript><img src=x>">', "`<noscript>`"),
    "script in svg": ("<svg><script>go()</script></svg>", "inside `<svg>`"),
    "script that closes itself": ("<script/>go()</script>", "does not close"),
    "unclosed script": ("<script>go()", "is not closed"),
    "comment in a script": ("<script><!--\n'<script>'\n</script>", "`<!--`"),
    "closing tag with more": ("<script>a</script x><img src=y></script>", "closing tag"),
    "nul": ("<p>\x00</p>", "NUL"),
}


@pytest.mark.parametrize("name", PAGES)
def test_a_page_that_is_refused(desk: Path, name: str) -> None:
    added, word = PAGES[name]
    page = desk / PAGE
    page.write_text(page.read_text() + added, encoding="utf-8")
    refused(desk, "screens/new-quote/page", PAGE, word)


@pytest.mark.parametrize(
    ("data", "word"), [(b"<p>\xff</p>", "not UTF-8"), (b" " * (512 * 1024 + 1), "larger than 512 KiB")]
)
def test_a_page_that_cannot_be_read(desk: Path, data: bytes, word: str) -> None:
    (desk / PAGE).write_bytes(data)
    refused(desk, "screens/new-quote/page", PAGE, word)


def test_a_page_outside_the_plugin_or_a_link(desk: Path) -> None:
    with pytest.raises(AppFileError, match="goes outside"):
        read_page(desk, "../x.html")
    (desk / PAGE).unlink()
    (desk / PAGE).symlink_to("/etc/hostname")
    refused(desk, PAGE, "symbolic link")


def test_the_scripts_of_a_page_are_named_as_a_browser_hashes_them(tmp_path: Path) -> None:
    (tmp_path / "p.html").write_bytes(
        b'\xef\xbb\xbf<!doctype html>\r\n<script src="/libs/b.js"></script><script src=/libs/a.js></script>'
        b"<script>\r\n  if (a < b && c) { x = '&amp;'; }\r</script><SCRIPT type=module>y()</SCRIPT>"
        b"<script></script><textarea>a &amp; b</textarea><a href='mailto:a@example.org'>write</a>"
    )
    page = read_page(tmp_path, "p.html")
    first = "\n  if (a < b && c) { x = '&amp;'; }\n"
    assert page.inline_scripts == tuple(
        base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() for s in (first, "y()")
    )
    assert page.libraries == ("/libs/a.js", "/libs/b.js")


@pytest.mark.parametrize("piece", ["<a ", "<a b='", "<!--", "</a ", "<p x=1 ", "&#", "<!doctype "])
def test_a_page_made_to_be_slow_is_answered(tmp_path: Path, piece: str) -> None:
    (tmp_path / "p.html").write_text(piece * ((500 * 1024) // len(piece)))
    with contextlib.suppress(AppFileError):
        read_page(tmp_path, "p.html")


def test_a_form_property_that_is_a_boolean_does_not_crash(desk: Path) -> None:
    app(desk, lambda d: block(d, "reminders/to-send")["choices"][0].pop("edit"))
    workflow(
        desk,
        "reminder",
        lambda d: transition(d, "t-approve")["task"]["form"]["properties"].update(message=True),
    )
    refused(desk, "choices/send", "requires `message`")


def test_settings_that_are_no_schema_do_not_crash(desk: Path) -> None:
    app(desk, lambda d: d.update(settings={"type": "object", "properties": 5}))
    app(
        desk,
        lambda d: screen(d, "today")["blocks"].append({"id": "hi", "type": "text", "text": "{settings.x}"}),
    )
    refused(desk, APP, "settings", "not a valid JSON Schema")


def test_a_template_may_ship_a_workflow_of_the_core(desk: Path) -> None:
    edit(
        desk,
        "templates/field-desk/manifest.yaml",
        lambda d: d["defaults"]["workflows"].append("template:default-request@1"),
    )
    load_directory(desk)


def test_an_agenda_places_its_cards_at_a_value_that_exists(desk: Path) -> None:
    agenda = {
        "id": "days",
        "type": "agenda",
        "source": {"workflow": "reminder"},
        "card": {"title": "{fields.client}"},
        "date": "fields.due_on",
    }
    app(desk, lambda d: screen(d, "today")["blocks"].append(agenda))
    load_directory(desk)
    app(desk, lambda d: block(d, "today/days").update(date="fields.nope"))
    refused(desk, "screens/today/blocks/days/date", "`fields.nope`")


def test_an_agent_that_holds_the_operation_through_a_profile(desk: Path) -> None:
    agent = {
        "catalogue": {"version": 1, "role": "brief", "summary": "Writes."},
        "agent": {
            "slug": "writer",
            "display_name": "Writer",
            "spec": {"mcp_servers": [{"profile": "mailbox/mail@1", "tools": ["send_message"]}]},
        },
    }
    (desk / "agents").mkdir()
    (desk / "agents/writer.yaml").write_text(yaml.safe_dump(agent))
    edit(desk, "plugin.yaml", lambda d: d["contents"].update(agents=["agents/writer.yaml"]))
    load_directory(desk)  # the app names a server: which profiles it serves is not read here

    def by_profile(doc: dict[str, Any]) -> None:
        need = doc["needs"]["connectors"][0]
        need.pop("server")
        need["profile"] = "plugin:mailbox/mail"

    app(desk, by_profile)
    refused(desk, "needs/connectors/mailbox", "`writer`", "`send_message`")


@pytest.mark.parametrize(
    "setting",
    [
        {"type": "string", "format": "password"},
        {"type": "string", "writeOnly": True},
        {"type": "string", "x-secret": True},
        {"type": "object", "properties": {"word": {"type": "string", "format": "password"}}},
    ],
)
def test_an_app_that_asks_for_a_secret_setting_is_refused_with_the_way_to_do_it(
    desk: Path, setting: dict[str, Any]
) -> None:
    app(desk, lambda d: d["settings"]["properties"].update(shop_key=setting))
    refused(desk, APP, "settings/properties/shop_key", "a connector's secret", "needs.connectors")


def test_a_setting_named_like_a_secret_word_is_not_one(desk: Path) -> None:
    app(desk, lambda d: d["settings"]["properties"].update(format={"type": "string"}, writeOnly={}))
    load_directory(desk)


def test_a_base_of_each_project_is_named_by_its_agents_without_a_warning(desk: Path) -> None:
    edit(
        desk,
        "templates/field-desk/manifest.yaml",
        lambda d: d["defaults"].update(knowledge=[{"slug": "price-list", "name": "P", "per_project": True}]),
    )
    (desk / "agents").mkdir(exist_ok=True)
    (desk / "agents" / "quoter.yaml").write_text(
        yaml.safe_dump(
            {
                "catalogue": {"version": 1, "role": "quoter", "summary": "Quotes.", "outputs": ["lines"]},
                "agent": {
                    "slug": "quoter",
                    "display_name": "Quoter",
                    "description": "Quotes.",
                    "spec": {"instructions": "Quote.", "knowledge": [{"slug": "{project}-price-list"}]},
                },
            }
        ),
        encoding="utf-8",
    )
    edit(desk, "plugin.yaml", lambda d: d["contents"].update(agents=["agents/quoter.yaml"]))
    assert not [w for w in load_directory(desk).warnings if "price-list" in w]


# -- the words a message starts from --------------------------------------------------------------------


@pytest.mark.parametrize("default", ["Hello {{ fields.client }}", "Hello {fields.client}", "{settings.name}"])
def test_a_default_that_would_be_sent_with_its_braces_is_refused(desk: Path, default: str) -> None:
    def change(doc: dict[str, Any]) -> None:
        transition(doc, "t-approve")["task"]["form"]["properties"]["message"].update(default=default)

    workflow(desk, "reminder", change)
    refused(desk, "the `default` of `message` is not filled", "write:")


def test_a_letter_is_filled_with_what_the_work_item_holds() -> None:
    item = {"fields": {"name": "Ada\nLovelace\u202e", "day": "2027-01-03", "odd": "2027-99-99", "n": 480.0}}
    words = "Hello {fields.name},\n\nSee you on {fields.day}.{fields.none} {fields.n} {outputs.note} {other}"
    said = app_cards.letter(words, item, {"note": "{fields.n}"}, "en")
    assert said == "Hello Ada Lovelace,\n\nSee you on 3 January 2027. 480 {fields.n} {other}"
    assert app_cards.letter("{fields.day}", item, {}, "fr") == "03/01/2027"
    assert app_cards.letter("{fields.day}", item, {}, "de") == "2027-01-03"
    assert app_cards.letter("{fields.odd}", item, {}, "en") == "2027-99-99"
