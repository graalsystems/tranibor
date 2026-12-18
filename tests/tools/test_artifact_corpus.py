# SPDX-License-Identifier: Apache-2.0
"""tools/artifact_corpus.py (S97-02): it plays Ask's corpus with Ask's own instructions and the chat's
document tools, judges every case (a failed one too, so a baseline shows how far it is), prints a row per
case, and refuses to start without a gateway key. The model and the judge are scripted here; a real run is
the baseline's."""

from __future__ import annotations

import json
from typing import Any

import pytest
import yaml

from tools import artifact_corpus as corpus

SUITE: dict[str, Any] = yaml.safe_load(corpus.CORPUS.read_text(encoding="utf-8"))
CASES = {case["name"]: case for case in SUITE["cases"]}
CHART = "c12-a-trend-over-twelve-months"
PAGE = "<canvas></canvas><script>const d=[182,176,190,171,168,159,149,163,155,148,142,137]</script>"


class Scripted:
    """Ask writes the chart, then answers; the judge scores every criterion it is shown."""

    def __init__(self, score: float) -> None:
        self.score = score
        self.bodies: list[dict[str, Any]] = []

    async def __call__(self, body: dict[str, Any]) -> dict[str, Any]:
        self.bodies.append(body)
        if (body.get("metadata") or {}).get("purpose") == "conversation_judge":
            criteria = [
                c for case in CASES.values() for c in (r["criterion"] for r in case.get("rubric") or [])
            ]
            shown = " ".join(str(m.get("content")) for m in body["messages"])
            scores = [{"criterion": c, "score": self.score, "reason": "ok"} for c in criteria if c in shown]
            return {"choices": [{"message": {"content": json.dumps({"scores": scores})}}]}
        if any(m.get("role") == "tool" for m in body["messages"]):
            return {"choices": [{"message": {"role": "assistant", "content": "The chart is ready."}}]}
        arguments = json.dumps({"name": "Monthly margin", "layout": "page", "content": PAGE})
        call = {
            "id": "w1",
            "type": "function",
            "function": {"name": "write_artifact", "arguments": arguments},
        }
        return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [call]}}]}


async def test_a_case_is_played_with_asks_instructions_and_the_chats_document_tools() -> None:
    model = Scripted(0.8)
    [outcome] = await corpus.play(SUITE, model, "ask-model", "judge-model", only="c12")
    first = model.bodies[0]
    assert first["model"] == "ask-model"
    assert first["messages"][0]["content"] == corpus.instructions()
    tools = {tool["function"]["name"]: tool["function"] for tool in first["tools"]}
    assert tools["write_artifact"]["description"].startswith("Write a document the person keeps")
    assert outcome.name == CHART and outcome.layouts == ["page"] and outcome.calls == ["write_artifact"]
    assert outcome.checks and outcome.passed == len(outcome.checks)
    assert outcome.score == 0.8
    assert model.bodies[-1]["model"] == "judge-model"
    assert "1/1 cases pass every assertion" in corpus.report([outcome])


async def test_a_case_that_fails_its_assertions_is_judged_all_the_same() -> None:
    model = Scripted(0.3)
    [outcome] = await corpus.play(SUITE, model, "m", "j", only="c13")
    assert outcome.layouts == ["page"] and outcome.passed < len(outcome.checks), "c13 must not write"
    assert outcome.score == 0.3, "the baseline shows how far a wrong answer is"
    row = outcome.as_json()
    assert row["case"].startswith("c13") and row["score"] == 0.3
    assert "0/1 cases pass every assertion" in corpus.report([outcome])


def test_without_a_key_nothing_is_played(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(corpus.KEY_VARIABLE, raising=False)
    assert corpus.main(["--gateway", "http://127.0.0.1:9", "--model", "m"]) == 2
    assert corpus.KEY_VARIABLE in capsys.readouterr().err


async def test_a_case_played_several_times_reports_the_runs_it_passed() -> None:
    outcomes = await corpus.play(SUITE, Scripted(0.8), "m", "j", only="c12", repeat=3)
    assert [o.run for o in outcomes] == [1, 2, 3]
    assert f"{CHART:<52} 3/3" in corpus.report(outcomes)
