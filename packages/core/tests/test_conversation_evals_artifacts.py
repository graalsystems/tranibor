# SPDX-License-Identifier: Apache-2.0
"""A conversation eval asserts on the artifacts a conversation wrote (S97-02, ADR 0309 §6): `must_write`
and `must_not_write` on the artifacts as they stand once the edits are applied, the document tools played
without a script, and a suite that names them accepted by the loader."""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from tranibor_core.conversation_evals import (
    ARTIFACT_TOOLS,
    Journal,
    ToolCall,
    evaluate_case,
    loop_tools,
    play_case,
    tools_named,
)
from tranibor_core.plugins import load_directory
from tranibor_core.prompt_loop import LoopTool

FIXTURE = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "investment-assistant"
SUITE = "evals/investment-assistant.yaml"
PAGE = "<h1>Margin by grade</h1><p>Total margin: 1 240 k</p>"


def _write(name: str, content: str, layout: str = "page") -> ToolCall:
    return ToolCall("write_artifact", {"name": name, "layout": layout, "content": content})


def _edit(name: str, old: str, new: str) -> ToolCall:
    return ToolCall("edit_artifact", {"name": name, "old": old, "new": new})


def _case(rules: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"name": "c", "turns": ["make it"], "assert": rules, **extra}


def _failures(rules: dict[str, Any], *calls: ToolCall) -> list[str]:
    result = evaluate_case(_case(rules), Journal(calls=list(calls), texts=["done"]))
    return [f"{check.kind}: {check.reason}" for check in result.failures]


# -- the artifacts of a journal ----


def test_an_edit_applies_to_what_was_written_and_a_second_write_replaces_it() -> None:
    journal = Journal(
        calls=[
            _write("Margins", PAGE),
            _edit("Margins", "1 240 k", "1 310 k"),
            _edit("Margins", "not in the text", "x"),
            _edit("Nowhere", "a", "b"),
            _write("Deck", "# Review", layout="slides"),
            _write("Deck", "# Quarterly review", layout="slides"),
        ]
    )
    held = journal.artifacts()
    assert set(held) == {"Margins", "Deck"}
    assert "1 310 k" in held["Margins"].content and held["Margins"].version == 2, (
        "the refused edit changed nothing"
    )
    assert held["Deck"].content == "# Quarterly review" and held["Deck"].version == 2


# -- must_write ----


def test_must_write_matches_the_layout_the_name_and_what_the_content_holds_and_lacks() -> None:
    rules = {
        "must_write": [{"layout": "page", "name": "margins", "contains": ["1 240 k"], "lacks": ["cdn.js"]}]
    }
    assert not _failures(rules, _write("Margins", PAGE))
    assert not _failures({"must_write": [{}]}, _write("Anything", "x", layout="document")), (
        "{} is any artifact"
    )


def test_must_write_fails_and_says_what_each_artifact_misses() -> None:
    rules = {"must_write": [{"layout": "page", "contains": ["1 310 k"], "lacks": [{"regex": "<h1>"}]}]}
    failures = _failures(rules, _write("Margins", PAGE), _write("Notes", "1 310 k", layout="document"))
    assert len(failures) == 1, failures
    assert "`Margins`: its content does not hold 1 310 k; its content holds /<h1>/" in failures[0]
    assert "`Notes`: its layout is `document`" in failures[0]


def test_must_write_reads_the_artifact_after_its_edits() -> None:
    rules = {"must_write": [{"contains": ["1 310 k"], "lacks": ["1 240 k"]}]}
    assert _failures(rules, _write("Margins", PAGE))
    assert not _failures(rules, _write("Margins", PAGE), _edit("Margins", "1 240 k", "1 310 k"))


def test_must_write_fails_when_nothing_was_written_or_a_pattern_is_broken() -> None:
    assert "wrote no artifact" in _failures({"must_write": [{}]})[0]
    assert (
        "not a regular expression"
        in _failures({"must_write": [{"contains": [{"regex": "("}]}]}, _write("a", "b"))[0]
    )


def test_a_phrase_matches_whole_words_without_case_and_a_regex_as_written() -> None:
    assert not _failures({"must_write": [{"name": "MARGIN"}]}, _write("Margin review", "x"))
    assert _failures({"must_write": [{"name": "marg"}]}, _write("Margin review", "x"))
    assert _failures({"must_write": [{"name": {"regex": "margin"}}]}, _write("Margin review", "x"))


# -- must_not_write ----


def test_must_not_write_refuses_any_document_call_even_a_refused_one() -> None:
    assert not _failures({"must_not_write": True})
    assert _failures({"must_not_write": True}, _write("Margins", PAGE))
    assert _failures({"must_not_write": True}, _edit("Nowhere", "a", "b")), "an attempt is a delivery tried"
    assert not _failures({"must_not_write": False}, _write("Margins", PAGE))


# -- playing a case ----


def _model(*steps: dict[str, Any]) -> Callable[[dict[str, Any]], Any]:
    script = list(steps)
    bodies: list[dict[str, Any]] = []

    async def complete(body: dict[str, Any]) -> dict[str, Any]:
        bodies.append(body)
        return {"choices": [{"message": script.pop(0)}]}

    complete.bodies = bodies  # type: ignore[attr-defined]
    return complete


def _call(tool: str, /, **arguments: Any) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": f"call-{tool}",
                "type": "function",
                "function": {"name": tool, "arguments": json.dumps(arguments)},
            }
        ],
    }


def _say(text: str) -> dict[str, Any]:
    return {"role": "assistant", "content": text}


async def test_the_document_tools_are_played_on_the_artifacts_without_a_script() -> None:
    case = _case({"must_write": [{"layout": "page", "contains": ["1 310 k"]}]})
    complete = _model(
        _call("write_artifact", name="Margins", layout="page", content=PAGE),
        _call("edit_artifact", name="Margins", old="1 240 k", new="1 310 k"),
        _call("edit_artifact", name="Margins", old="gone", new="x"),
        _say("Here is the page."),
    )
    tools = loop_tools(sorted({tool for _, tool in tools_named(case)}))
    journal = await play_case(case, instructions="x", tools=tools, complete=complete)
    answers = [m["content"] for m in complete.bodies[-1]["messages"] if m["role"] == "tool"]  # type: ignore[attr-defined]
    assert answers[0] == "Wrote `Margins`, version 1."
    assert answers[1] == "Edited `Margins`, version 2."
    assert answers[2].startswith("not edited: ")
    assert evaluate_case(case, journal).passed


BOARD = (
    '<script type="application/tranibor-records+json">{"collections":[{"name":"steps","scope":"shared",'
    '"schema":{"type":"object","properties":{"label":{"type":"string"},"done":{"type":"boolean"}},'
    '"required":["label"]}}]}</script><main></main>'
)


async def test_write_records_is_played_against_the_manifest_of_the_page_written_before() -> None:
    """S97-09f (ADR 0314 §7): a case that does not script `write_records` gets the platform's checks: the
    artifact is a page of the conversation, its manifest declares the collection, each record fits it. A
    write of records changes no artifact, and `must_not_write` counts it as a write."""
    case = _case({"must_write": [{"layout": "page", "contains": ["application/tranibor-records+json"]}]})
    step = {"id": "s1", "data": {"label": "Copy", "done": None}}
    complete = _model(
        _call("write_records", artifact="Board", collection="steps", records=[step]),
        _call("write_artifact", name="Board", layout="page", content=BOARD),
        _call("write_records", artifact="Board", collection="tickets", records=[step]),
        _call("write_records", artifact="Board", collection="steps", records=[{"id": "s2", "data": {}}]),
        _call("write_records", artifact="Board", collection="steps", records=[step]),
        _say("The board keeps its steps."),
    )
    tools = loop_tools(sorted({tool for _, tool in tools_named(case)}))
    journal = await play_case(case, instructions="x", tools=tools, complete=complete)
    answers = [m["content"] for m in complete.bodies[-1]["messages"] if m["role"] == "tool"]  # type: ignore[attr-defined]
    assert answers == [
        "not written: this discussion has no artifact `Board`.",
        "Wrote `Board`, version 1.",
        "not written: `Board` declares no collection `tickets`.",
        "not written: record `s2`: `label` is required.",
        "Wrote 1 records of `steps` in `Board`.",
    ]
    assert [a.version for a in journal.artifacts().values()] == [1], "records are not a version of the page"
    assert evaluate_case(case, journal).passed
    records_only = Journal(calls=[ToolCall("write_records", {"artifact": "Board"})], texts=["done"])
    assert not evaluate_case(_case({"must_not_write": True}), records_only).passed


async def test_a_scripted_answer_of_a_document_tool_wins() -> None:
    case = _case({}, tool_results={"write_artifact": "not created: the discussion is read-only."})
    complete = _model(
        _call("write_artifact", name="Margins", layout="page", content=PAGE), _say("I could not.")
    )
    await play_case(case, instructions="x", tools=loop_tools(["write_artifact"]), complete=complete)
    answers = [m["content"] for m in complete.bodies[-1]["messages"] if m["role"] == "tool"]  # type: ignore[attr-defined]
    assert answers == ["not created: the discussion is read-only."]


def test_a_case_that_asserts_on_artifacts_names_the_document_tools() -> None:
    assert {tool for _, tool in tools_named(_case({"must_write": [{}]}))} == ARTIFACT_TOOLS
    assert {tool for _, tool in tools_named(_case({"must_not_write": True}))} == ARTIFACT_TOOLS
    assert not tools_named(_case({"must_not_write": False}))


def test_loop_tools_keeps_the_definition_the_caller_gives() -> None:
    real = LoopTool("write_artifact", "Write a document the person keeps", {"type": "object"})
    offered = {tool.name: tool for tool in loop_tools(["write_artifact", "x__y"], {"write_artifact": real})}
    assert offered["write_artifact"] is real
    assert offered["x__y"].description == "the operation `x__y`"


# -- the loader ----


def test_a_suite_that_asserts_on_artifacts_is_accepted_by_the_loader(tmp_path: Path) -> None:
    root = tmp_path / "investment-assistant"
    shutil.copytree(FIXTURE, root)
    path = root / SUITE
    doc = yaml.safe_load(path.read_text())
    doc["cases"][0]["assert"]["must_not_write"] = True
    doc["cases"][0]["tool_results"]["edit_artifact"] = "not edited: read-only."
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    assert SUITE in load_directory(root).files
