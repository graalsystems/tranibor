"""The research task of plugins/ask (ADR 0239, S63-76): the workflow routes on the planner's verdict, a run
with a restricted input or a file never reaches the agent that holds the web, the report's shape is gated, and
the manifest declares the task as S63-75 asks.

What this proves: the structure. The only agent that holds the web is reached through `web: "yes"` alone,
every other path ends at an agent whose web is closed in its spec (ADR 0127), the planner's instructions say
when the verdict is `no`, and the report gate refuses a report without its Summary first, its numbered sources
or its classification line. What it does not prove: that a model sets `web: "no"` when it should (the verdict
is the model's reading of the inputs; the closed agent and the web agent's own re-check are the defence), nor
that the platform runs the steps in gVisor (a project policy, ADR 0227, not a workflow field), nor that a run
reads the organisation's knowledge on the initiator's behalf (not delivered: a run searches only the bases its
agent names, ADR 0051), nor that the report's restricted marking follows the input (the writer writes it)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import jsonschema
import pytest
from tranibor_contracts import StageOutputs, StageResult, StageStatus
from tranibor_contracts.workflow import AgentActor
from tranibor_core import GateContext, evaluate
from tranibor_core.dsl.engine import WorkflowEngine
from tranibor_core.dsl.parser import parse_workflow
from tranibor_core.dsl.validator import validate_workflow
from tranibor_core.plugins import load_directory

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugins" / "ask"
WORKFLOW = parse_workflow((PLUGIN / "workflows" / "research.yaml").read_text(encoding="utf-8"))[0]
ENGINE = WorkflowEngine(WORKFLOW)
LOADED = load_directory(PLUGIN)

WEB_AGENT = "research-web-gatherer"
CLOSED_AGENTS = ("research-planner", "research-offline-gatherer", "research-writer")


def _web(agent: str) -> list[str]:
    return list(LOADED.agents[agent]["agent"]["spec"]["tools"]["web"])


def _next(web: str, check_plan: str) -> str:
    chosen = ENGINE.select_transition("planned", None, {"web": web, "check_plan": check_plan})
    assert chosen is not None
    return chosen.to


def _slug(actor: str) -> str | None:
    found = WORKFLOW.actors[actor]
    return found.agent if isinstance(found, AgentActor) else None


def _agent_of(state: str, *, after_check: bool = False) -> str:
    """The agent the work item meets from `state`, following a person's check when there is one."""
    transition = WORKFLOW.transitions_from(state)[0]
    if WORKFLOW.states[state].kind == "wait" and state.startswith("awaiting_check"):
        assert after_check or transition.to.startswith("gather")
        return _agent_of(transition.to)
    assert transition.by is not None
    slug = _slug(transition.by)
    assert slug is not None
    return slug


def test_the_workflow_is_valid_and_its_task_is_declared_as_the_adr_asks() -> None:
    report = validate_workflow(WORKFLOW)
    assert report.valid and not report.errors and not report.warnings
    task = next(t for t in LOADED.assistants["ask"]["tasks"] if t["name"] == "research")
    assert task["workflow"] == "workflows/research.yaml"
    assert task["triggers"] == [{"kind": "on_demand"}]
    assert task["confirm"] == "proposal"
    assert task["deliver"] == ["inbox", "conversation"]
    assert 0 < task["max_cost_usd"] <= WORKFLOW.budget.ticket_usd  # type: ignore[union-attr]


def test_the_inputs_are_a_question_a_focus_card_and_file_references() -> None:
    schema: dict[str, Any] = WORKFLOW.metadata.inputs  # type: ignore[assignment]
    check = jsonschema.Draft202012Validator(schema)
    assert not list(
        check.iter_errors({"question": "q", "focus": "card", "files": ["file:1"], "restricted": True})
    )
    assert list(check.iter_errors({"focus": "card"})), "a question is required"
    assert list(check.iter_errors({"question": "q", "web": "yes"})), "no input names the web"
    assert list(check.iter_errors({"question": "q", "files": "file:1"})), "file references are a list"
    assert list(check.iter_errors({"question": "q", "restricted": "yes"})), "restricted is a boolean"
    assert WORKFLOW.metadata.attachments is not None, "the discussion's files arrive as attachments"


@pytest.mark.parametrize("check_plan", ["yes", "no"])
def test_a_plan_without_the_web_never_reaches_the_agent_that_holds_it(check_plan: str) -> None:
    state = _next("no", check_plan)
    assert _agent_of(state, after_check=True) == "research-offline-gatherer"
    assert _web("research-offline-gatherer") == []


def test_only_a_web_yes_reaches_the_web_agent() -> None:
    assert _agent_of(_next("yes", "no")) == WEB_AGENT
    assert _agent_of(_next("yes", "yes"), after_check=True) == WEB_AGENT
    for odd in ("", "maybe", "true"):
        assert _agent_of(_next(odd, "no")) == "research-offline-gatherer", odd
    reaches_web = [t.id for t in WORKFLOW.transitions if t.by is not None and _slug(t.by) == WEB_AGENT]
    assert reaches_web == ["t-gather-web"]
    into_gather_web = {t.id: t.when for t in WORKFLOW.transitions if t.to == "gather_web"}
    assert set(into_gather_web) == {"t-route-web", "t-check-web"}
    assert into_gather_web["t-route-web"] == {"web": "yes"}
    check_web_entry = next(t for t in WORKFLOW.transitions if t.to == "awaiting_check_web")
    assert check_web_entry.when == {"check_plan": "yes", "web": "yes"}


def test_the_plan_check_is_off_unless_asked_and_is_a_person_step() -> None:
    assert _next("yes", "no") == "gather_web" and _next("no", "no") == "gather_offline"
    assert _next("yes", "yes") == "awaiting_check_web" and _next("no", "yes") == "awaiting_check_offline"
    assert WORKFLOW.metadata.inputs["properties"]["check_plan"]["default"] is False  # type: ignore[index]
    actor = WORKFLOW.actors["checker"]
    assert actor.type == "human"


def test_the_web_is_closed_in_every_agent_but_one() -> None:
    assert _web(WEB_AGENT) == ["search", "fetch"]
    for slug in CLOSED_AGENTS:
        assert _web(slug) == [], f"{slug} must hold no web (ADR 0127)"
    # The house assistant names `search` and `fetch` (S63-85, ADR 0238): offered in a discussion under the ceiling,
    # and withdrawn after a restricted read. `fetch` only reads a page its own searches returned.
    assert LOADED.agents["ask"]["agent"]["spec"]["tools"]["web"] == ["search", "fetch"]


def test_every_agent_of_the_workflow_is_one_of_the_plugin() -> None:
    used = {a.agent for a in WORKFLOW.actors.values() if isinstance(a, AgentActor)}
    assert used == {WEB_AGENT, *CLOSED_AGENTS}
    assert used <= set(LOADED.agents)


def test_the_planner_says_no_web_for_a_restricted_input_or_a_file() -> None:
    text = " ".join(LOADED.agents["research-planner"]["agent"]["spec"]["instructions"].split())
    for needle in (
        "It is `no`, always, when `restricted` is true",
        "when `files` lists at least one file",
        "when attachments are handed to the run",
        "or when you are not sure",
    ):
        assert needle in text, needle
    web = " ".join(LOADED.agents[WEB_AGENT]["agent"]["spec"]["instructions"].split())
    assert "do not call `web_search` or `web_fetch` at all" in web
    assert "the inputs are the authority, not the plan" in web


REPORT = (
    "Classification: standard\n\n## Summary\nThe answer, in a line [1].\n\n## Findings\nA claim [1].\n\n"
    "## Open questions\nNone.\n\n## Sources\n[1] Leave policy, 2026-03\n"
)


def _gate(report: str) -> Any:
    ctx = GateContext(
        result=StageResult(
            status=StageStatus.DONE, summary="ok", outputs=StageOutputs.model_validate({"report": report})
        )
    )
    transition = next(t for t in WORKFLOW.transitions if t.id == "t-write")
    params = next(g.params for g in transition.gates if getattr(g, "name", g) == "output_sections")
    return evaluate("output_sections", ctx, params)


def test_a_report_with_its_summary_first_and_numbered_sources_passes() -> None:
    assert _gate(REPORT).passed
    assert _gate(REPORT.replace("standard", "restricted")).passed


@pytest.mark.parametrize(
    ("name", "report"),
    [
        ("no summary", REPORT.replace("## Summary", "## Overview")),
        (
            "summary after the findings",
            REPORT.replace("## Summary\nThe answer, in a line [1].\n\n", "").replace(
                "## Open questions", "## Summary\nlate [1].\n\n## Open questions"
            ),
        ),
        ("no sources section", REPORT.replace("## Sources", "## References")),
        ("sources not numbered", REPORT.replace("[1] Leave policy", "- Leave policy")),
        ("no classification line", REPORT.replace("Classification: standard\n\n", "")),
        ("classification not first", "Hello\n" + REPORT),
        ("unknown classification", REPORT.replace("standard", "public")),
    ],
)
def test_a_report_missing_its_shape_is_refused(name: str, report: str) -> None:
    assert not _gate(report).passed, name


def test_the_cost_cap_is_the_workflows_and_the_task_s() -> None:
    assert WORKFLOW.budget is not None and WORKFLOW.budget.ticket_usd == 2
    assert WORKFLOW.budget.on_exceeded == "needs_human"
    task = next(t for t in LOADED.assistants["ask"]["tasks"] if t["name"] == "research")
    assert task["max_cost_usd"] == 2


def _transition(transition_id: str) -> Any:
    return next(t for t in WORKFLOW.transitions if t.id == transition_id)


def test_no_discussion_file_is_handed_to_the_agent_that_holds_the_web() -> None:
    assert "attachments" not in _transition("t-gather-web").inputs
    assert "attachments" in _transition("t-gather-offline").inputs
    assert _slug(_transition("t-gather-web").by) == WEB_AGENT


def test_the_agent_that_holds_the_web_holds_no_knowledge_tool_so_no_read_can_precede_a_web_call() -> None:
    spec = LOADED.agents[WEB_AGENT]["agent"]["spec"]
    assert spec["tools"]["web"] == ["search", "fetch"]
    assert spec["tools"]["catalogue"] == [] and not spec.get("knowledge")
    for slug, agent in LOADED.agents.items():
        if slug.startswith("research-"):
            assert not any(t.startswith("knowledge") for t in agent["catalogue"]["tools"]), slug
            assert not agent["agent"]["spec"].get("knowledge"), slug


def test_the_prompts_name_only_tools_a_run_exposes() -> None:
    """`knowledge_get` is the chat's tool and `knowledge_search` searches only a run's own bases (ADR 0051): a
    prompt that sends a run agent to either would send it to a tool that does not serve it."""
    for slug, agent in LOADED.agents.items():
        if not slug.startswith("research-"):
            continue
        text = agent["agent"]["spec"]["instructions"]
        assert "knowledge_get" not in text and "knowledge_search" not in text, slug
