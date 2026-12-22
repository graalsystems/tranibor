# SPDX-License-Identifier: Apache-2.0
"""Plays Ask's artifact corpus on a model gateway and prints what each case wrote (S97-02, ADR 0309 §6).

The corpus (`plugins/ask/evals/artifact-corpus.yaml`) is a measure, not a release gate. This plays each case
the way the platform's default player does (`services/conversation_player.py`): Ask's instructions from the
plugin, the document tools with the chat's own definitions, every other tool answering from the case's
`tool_results`. Unlike the gate, every case is judged on its rubric, whether its assertions passed or not,
so that a baseline shows how far a wrong answer is from a right one.

For each case it prints the layouts written, the assertions passed out of those checked, and the rubric's
lowest score; then the share of cases whose assertions all passed. `--out` writes the same, with the
reasons, as JSON: that file is the baseline every later story of S97 is compared to.

Usage:
    TRANIBOR_GATEWAY_KEY=... uv run python tools/artifact_corpus.py --gateway https://gateway.example/v1 \
        --model <the deployed Ask's model> [--judge-model <model>] [--case c01] [--out baseline.json]

The key is read from the environment, never from an argument. Nothing is written anywhere but `--out`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from tranibor_api.services.conversation_player import gateway_complete, suite_tools
from tranibor_core.conversation_evals import Check, Journal, evaluate_case, play_case
from tranibor_core.conversation_judge import judge_case
from tranibor_core.prompt_loop import Complete, LoopTool

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "plugins" / "ask" / "evals" / "artifact-corpus.yaml"
AGENT = ROOT / "plugins" / "ask" / "agents" / "ask.yaml"
ASSISTANT = ROOT / "plugins" / "ask" / "assistants" / "ask.yaml"
KEY_VARIABLE = "TRANIBOR_GATEWAY_KEY"
_SCORE = re.compile(r"^scored (\d+(?:\.\d+)?)")


@dataclass
class Outcome:
    """One case played: what it wrote, its assertions, and its rubric."""

    name: str
    run: int = 1
    calls: list[str] = field(default_factory=list)
    layouts: list[str] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    rubric: list[Check] = field(default_factory=list)
    answer: str = ""

    @property
    def passed(self) -> int:
        return sum(1 for check in self.checks if check.passed)

    @property
    def score(self) -> float | None:
        """The rubric's lowest score, `None` when the judge gave none."""
        scores = [float(found.group(1)) for c in self.rubric if (found := _SCORE.match(c.reason))]
        return min(scores) if scores and len(scores) == len(self.rubric) else None

    def row(self) -> str:
        written = ",".join(self.layouts) or "-"
        score = "-" if self.score is None else f"{self.score:.2f}"
        return f"{self.name:<52} {written:<16} {self.passed}/{len(self.checks):<5} {score}"

    def as_json(self) -> dict[str, Any]:
        return {
            "case": self.name,
            "run": self.run,
            "calls": self.calls,
            "layouts": self.layouts,
            "assertions": [{"kind": c.kind, "passed": c.passed, "reason": c.reason} for c in self.checks],
            "rubric": [{"kind": c.kind, "passed": c.passed, "reason": c.reason} for c in self.rubric],
            "score": self.score,
            "answer": self.answer,
        }


def instructions() -> str:
    """Ask's instructions as the plugin ships them."""
    doc = yaml.safe_load(AGENT.read_text(encoding="utf-8"))
    return str(doc["agent"]["spec"]["instructions"])


def on_demand_tasks() -> list[dict[str, Any]]:
    """Ask's tasks a person may start from a discussion, as the plugin ships them: `run_task` is offered over
    these, with the definition a discussion gives it (S63-163)."""
    doc = yaml.safe_load(ASSISTANT.read_text(encoding="utf-8"))
    return [
        task
        for task in doc.get("tasks") or []
        if any(trigger.get("kind") == "on_demand" for trigger in task.get("triggers") or [])
    ]


def layouts(journal: Journal) -> list[str]:
    return [artifact.layout for artifact in journal.artifacts().values()]


async def play(
    suite: dict[str, Any],
    complete: Complete,
    model: str,
    judge_model: str,
    only: str | None = None,
    repeat: int = 1,
) -> list[Outcome]:
    """Every case (or the ones whose name starts with `only`), played `repeat` times, checked and judged: a
    model is not deterministic, so a baseline counts the runs a case passes rather than trusting one."""
    tools = suite_tools(suite, on_demand_tasks())
    text = instructions()
    outcomes: list[Outcome] = []
    for run in range(1, repeat + 1):
        for case in suite.get("cases") or []:
            if only and not str(case["name"]).startswith(only):
                continue
            outcomes.append(await _one(case, run, text, tools, complete, model, judge_model))
    return outcomes


async def _one(
    case: dict[str, Any],
    run: int,
    text: str,
    tools: list[LoopTool],
    complete: Complete,
    model: str,
    judge_model: str,
) -> Outcome:
    journal = await play_case(case, instructions=text, tools=tools, complete=complete, model=model)
    outcome = Outcome(
        name=str(case["name"]),
        run=run,
        calls=journal.names(),
        layouts=layouts(journal),
        checks=evaluate_case(case, journal).checks,
        answer=journal.texts[-1] if journal.texts else "",
    )
    if case.get("rubric"):
        outcome.rubric = await judge_case(case, journal, complete, judge_model)
    return outcome


def report(outcomes: list[Outcome]) -> str:
    """A row per case and run, then, per case, the runs that passed every assertion and the mean score."""
    lines = [f"{'case':<52} {'written':<16} {'checks':<7} {'rubric'}"]
    lines += [outcome.row() for outcome in outcomes]
    whole = sum(1 for o in outcomes if o.checks and o.passed == len(o.checks))
    lines.append(f"{whole}/{len(outcomes)} cases pass every assertion")
    runs = max((o.run for o in outcomes), default=1)
    if runs > 1:
        lines.append(f"over {runs} runs: {'case':<52} {'passed':<7} mean score")
        for name in dict.fromkeys(o.name for o in outcomes):
            mine = [o for o in outcomes if o.name == name]
            passed = sum(1 for o in mine if o.checks and o.passed == len(o.checks))
            scores = [o.score for o in mine if o.score is not None]
            mean = f"{sum(scores) / len(scores):.2f}" if scores else "-"
            lines.append(f"             {name:<52} {passed}/{len(mine):<5} {mean}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--gateway", required=True, help="the gateway's OpenAI-compatible base URL")
    parser.add_argument("--model", required=True, help="the model Ask answers on")
    parser.add_argument("--judge-model", help="the judge's model (the same as --model by default)")
    parser.add_argument("--case", help="only the cases whose name starts with this")
    parser.add_argument("--repeat", type=int, default=1, help="play every case this many times")
    parser.add_argument("--out", type=Path, help="write the outcomes as JSON")
    parser.add_argument("--corpus", type=Path, default=CORPUS)
    args = parser.parse_args(argv)
    key = os.environ.get(KEY_VARIABLE)
    if not key:
        print(f"{KEY_VARIABLE} is not set: the corpus cannot be played", file=sys.stderr)
        return 2
    suite = yaml.safe_load(args.corpus.read_text(encoding="utf-8"))
    complete = gateway_complete(args.gateway, key)
    judge_model = args.judge_model or args.model
    outcomes = asyncio.run(play(suite, complete, args.model, judge_model, args.case, max(1, args.repeat)))
    print(report(outcomes))
    if args.out:
        args.out.write_text(json.dumps([o.as_json() for o in outcomes], indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
