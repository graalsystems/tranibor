"""A review round re-checks what changed (S101-04, ADR 0329).

One round of review changes cost about 16 minutes on a real project: address, test, document, review,
each from zero. Three things change, each proven here on the real interpreter, the fakes and Temporal's
test server:

1. a transition's `when` reads which kinds of file a step's own commits changed, measured by the runner
   (`changed_code`, `changed_tests`, `changed_docs`), so a fix that touched no code goes straight back to
   its reviewer; an agent writing `changed_code: false` itself changes nothing;
2. a reviewer run again is handed its previous run (its verdict, its remarks) and the commit it judged;
3. a work item escalated after its review asked for changes too often can be sent back to fixing, with
   one more review and the person's words as `human_feedback` (#3306).

The histories replay and are archived for the next changes.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from typing import Any

import pytest
from tranibor_contracts import Artifacts, Evidence, StageResult
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, recording_history, stage_result
from .kits.escalation import requests_of
from .test_interpreter import _ticket, _wait_state, _wait_until, start

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"

#: The shape of the production project's development workflow (learning-dev v5), its review round kept. Its
#: responder carries `implement` where learning-dev's carries `address_review`: that role and its playbook
#: are the `software-delivery` plugin's (ADR 0181, round D), and the round runs the same on the core's roles.
REVIEW_ROUND = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: review-round, version: 1 }
initial: inbox
actors:
  developer: { type: agent, role: implement, model: "profile:standard" }
  tester: { type: agent, role: verify, model: "profile:standard" }
  docs_writer: { type: agent, role: brief, model: "profile:standard" }
  reviewer: { type: agent, role: review, model: "profile:standard" }
  responder: { type: agent, role: implement, model: "profile:standard" }
  platform: { type: system }
  maintainers: { type: human, group: maintainers, sla_hours: 8 }
states:
  inbox: { display: Planned }
  implemented: { display: Coded }
  tested: { display: Tested }
  documented: { display: Documented }
  addressing_review: { display: Review changes }
  addressed: { display: Review changes made }
  reviewed: { display: Reviewed, terminal: true }
  needs_human: { display: Waits for a maintainer, kind: wait }
  abandoned: { display: Abandoned, terminal: true }
transitions:
  - { id: t-develop, from: inbox, to: implemented, by: developer }
  - { id: t-test, from: implemented, to: tested, by: tester }
  - { id: t-docs, from: tested, to: documented, by: docs_writer }
  - id: t-review
    from: documented
    to: reviewed
    by: reviewer
    outputs: [review_markdown, verdict]
    gates: [{ name: outputs_in, params: { values: { verdict: [approve] } } }]
    on_changes_requested: { to: addressing_review, max_attempts: 2, escalate_to: needs_human }
  - id: t-address
    from: addressing_review
    to: addressed
    by: responder
    inputs: [review_markdown, human_feedback]
  - { id: t-back-to-review, from: addressed, to: documented, by: platform, when: { changed_code: false } }
  - { id: t-retest, from: addressed, to: implemented, by: platform }
  - { id: t-abandon, from: needs_human, to: abandoned, by: maintainers }
defaults:
  needs_human: { on_answer: resume, on_abandon: abandoned }
"""

JUDGED = "c0ffee0000000000000000000000000000000001"


def _measured(**kinds: bool) -> Evidence:
    """The facts the runner measures on a step's commits (ADR 0329), marked as measured."""
    facts: dict[str, str | int | float | bool] = {f"changed_{kind}": value for kind, value in kinds.items()}
    return Evidence(facts=facts, measured=sorted(f"facts.{name}" for name in facts))


def _review(verdict: str, remark: str) -> StageResult:
    return stage_result(
        f"review: {verdict}",
        outputs={"verdict": verdict, "review_markdown": remark},
        artifacts=Artifacts(reports={"end_commit": JUDGED}),
    )


class Script:
    """The agents' answers, by transition, in order; every stage input is kept."""

    def __init__(self, answers: dict[str, list[StageResult]]) -> None:
        self.answers = {key: list(results) for key, results in answers.items()}
        self.seen: list[Any] = []

    def __call__(self, stage_input: Any) -> StageResult:
        self.seen.append(stage_input)
        queue = self.answers.get(stage_input.transition.id)
        if queue:
            return queue.pop(0) if len(queue) > 1 else queue[0]
        return stage_result(f"{stage_input.transition.id} done")

    def inputs_of(self, transition: str) -> list[Any]:
        return [seen for seen in self.seen if seen.transition.id == transition]


async def _replay_and_archive(handle: Any, name: str) -> None:
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    history = await handle.fetch_history()
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / name
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def _run_to_the_end(
    setup: Fixture, temporal_env: Any, worker_factory: Any, script: Script, name: str
) -> Any:
    await use_workflow(setup, REVIEW_ROUND)
    setup.adapters.executor.handler = script
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            handle = await start(temporal_env, setup)
            outcome = await asyncio.wait_for(handle.result(), timeout=60)
            await _replay_and_archive(handle, name)
    return outcome


async def test_a_fix_that_changed_no_code_goes_straight_back_to_its_reviewer(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    script = Script(
        {
            "t-review": [_review("request_changes", "Name the null case."), _review("approve", "Good.")],
            "t-address": [
                stage_result("wording fixed", evidence=_measured(code=False, tests=False, docs=True))
            ],
        }
    )
    outcome = await _run_to_the_end(
        setup, temporal_env, worker_factory, script, "wi-review-round-skips-the-tests-S101-04.json"
    )
    assert outcome["state"] == "reviewed"
    assert len(script.inputs_of("t-test")) == 1, "a fix that changed no code is not tested again"
    assert len(script.inputs_of("t-docs")) == 1, "nor documented again"
    assert len(script.inputs_of("t-review")) == 2


async def test_a_fix_that_changed_code_is_tested_again_whatever_its_agent_says(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The responder writes `changed_code: false` itself, while its commits changed code: the measured fact
    wins, and the work item goes back to the tests."""
    lying = stage_result(
        "fixed", outputs={"changed_code": False}, evidence=_measured(code=True, tests=True, docs=False)
    )
    script = Script(
        {
            "t-review": [_review("request_changes", "The loop is off by one."), _review("approve", "Good.")],
            "t-address": [lying],
        }
    )
    outcome = await _run_to_the_end(
        setup, temporal_env, worker_factory, script, "wi-review-round-retests-code-S101-04.json"
    )
    assert outcome["state"] == "reviewed"
    assert len(script.inputs_of("t-test")) == 2, "a fix that changed code is tested again"


async def test_a_fix_measured_by_no_runner_takes_the_default(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """A runner older than ADR 0329 measures nothing: `when` never matches, and the work item is tested
    again, as before."""
    script = Script(
        {
            "t-review": [_review("request_changes", "Rename it."), _review("approve", "Good.")],
            "t-address": [stage_result("renamed", outputs={"changed_code": False})],
        }
    )
    outcome = await _run_to_the_end(
        setup, temporal_env, worker_factory, script, "wi-review-round-unmeasured-S101-04.json"
    )
    assert outcome["state"] == "reviewed"
    assert len(script.inputs_of("t-test")) == 2


async def test_a_reviewer_run_again_is_given_its_previous_run_and_the_commit_it_judged(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    script = Script(
        {
            "t-review": [_review("request_changes", "Name the null case."), _review("approve", "Good.")],
            "t-address": [stage_result("fixed", evidence=_measured(code=False, tests=False, docs=True))],
        }
    )
    await _run_to_the_end(
        setup, temporal_env, worker_factory, script, "wi-review-round-previous-run-S101-04.json"
    )
    first, second = script.inputs_of("t-review")
    assert first.previous_run is None, "a first review starts from the change"
    assert second.previous_run is not None
    assert second.previous_run.transition == "t-review"
    assert second.previous_run.attempt == 1
    assert second.previous_run.outputs["verdict"] == "request_changes"
    assert second.previous_run.outputs["review_markdown"] == "Name the null case."
    assert second.delivery is not None and second.delivery.previous_run_head == JUDGED
    # The responder ran once: it has no previous run of its own.
    (address,) = script.inputs_of("t-address")
    assert address.previous_run is None


def _spec_round(*, fresh: bool) -> str:
    """The review round where the reviewer reads `spec_markdown`, the developer writes it and the responder
    rewrites it (ADR TRANIBOR-18); `fresh` declares `fresh_context` on the reviewer."""
    flag = ", fresh_context: true" if fresh else ""
    return (
        REVIEW_ROUND.replace(
            'reviewer: { type: agent, role: review, model: "profile:standard" }',
            f'reviewer: {{ type: agent, role: review, model: "profile:standard"{flag} }}',
        )
        .replace(
            "  - { id: t-develop, from: inbox, to: implemented, by: developer }",
            "  - { id: t-develop, from: inbox, to: implemented, by: developer, outputs: [spec_markdown] }",
        )
        .replace(
            "    outputs: [review_markdown, verdict]\n",
            "    inputs: [spec_markdown]\n    outputs: [review_markdown, verdict]\n",
        )
        .replace(
            "    inputs: [review_markdown, human_feedback]\n",
            "    inputs: [review_markdown, human_feedback]\n    outputs: [spec_markdown]\n",
        )
    )


async def _spec_review_round(setup: Fixture, temporal_env: Any, worker_factory: Any, fresh: bool) -> Script:
    script = Script(
        {
            "t-develop": [stage_result("specified", outputs={"spec_markdown": "spec v1"})],
            "t-review": [_review("request_changes", "Name the null case."), _review("approve", "Good.")],
            "t-address": [
                stage_result(
                    "rewritten",
                    outputs={"spec_markdown": "spec v2"},
                    evidence=_measured(code=False, tests=False, docs=True),
                )
            ],
        }
    )
    await use_workflow(setup, _spec_round(fresh=fresh))
    setup.adapters.executor.handler = script
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            handle = await start(temporal_env, setup)
            await asyncio.wait_for(handle.result(), timeout=60)
    return script


async def test_a_fresh_reviewer_run_again_is_given_its_refusal_and_no_former_answer(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    script = await _spec_review_round(setup, temporal_env, worker_factory, fresh=True)
    first, second = script.inputs_of("t-review")
    assert first.previous_run is None
    # The verdicts of the guarantee that refused the first pass travel; the former answer does not.
    assert second.previous_run is not None and second.previous_run.gate_failures
    assert not second.previous_run.outputs, "fresh_context: true hands no former answer (ADR TRANIBOR-18)"
    assert second.delivery is None or second.delivery.previous_run_head is None


async def test_a_reviewer_run_again_is_told_which_declared_input_was_rewritten(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    script = await _spec_review_round(setup, temporal_env, worker_factory, fresh=False)
    _, second = script.inputs_of("t-review")
    assert second.previous_run is not None
    assert second.previous_run.outputs["verdict"] == "request_changes"
    assert second.previous_run.changed_inputs == ["spec_markdown"]


async def test_a_work_item_whose_reviews_ran_out_is_sent_back_to_fixing(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """#3306: the review asked for changes twice and the work item escalated. Its request says why; the
    maintainer sends it back with what to fix: the responder reads their words, the review gets ONE more
    attempt, and asking for changes again escalates again."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    script = Script(
        {
            "t-review": [_review("request_changes", "The null case crashes.")],
            "t-address": [stage_result("tried", evidence=_measured(code=False, tests=False, docs=True))],
        }
    )
    await use_workflow(setup, REVIEW_ROUND)
    setup.adapters.executor.handler = script
    with temporal_env.auto_time_skipping_disabled():
        async with worker_factory():
            handle = await start(temporal_env, setup)
            await _wait_state(handle, "needs_human")
            await _wait_until(handle, "the abandon is offered", lambda s: s["pending_request"])
            (offered,) = [r for r in await requests_of(setup) if r.transition_id == "t-abandon"]
            assert offered.payload["summary"].startswith("`t-review` asked for changes 2 times.")
            assert offered.payload["send_back_to"] == "addressing_review"
            assert offered.payload["gives_up"] is True
            assert len(script.inputs_of("t-review")) == 2

            await handle.signal(
                "human_decision",
                {
                    "approved": False,
                    "kind": "reject",
                    "decided_by": "marie",
                    "reason": "Guard the null case in parse().",
                    "request_id": offered.id,
                },
            )
            # Sent back: fixed, reviewed once more, and escalated again on a third request for changes.
            await _wait_until(
                handle,
                "the third review escalates",
                lambda s: s["state"] == "needs_human" and s["pending_request"] not in (None, offered.id),
            )
            assert len(script.inputs_of("t-address")) == 2, "the work item went back to fixing"
            assert len(script.inputs_of("t-review")) == 3, "the review got one more attempt, not two"
            async with session_scope() as session:
                item = await session.get(WorkItem, setup.work_item_id)
                assert item is not None
                assert (item.documents or {}).get("human_feedback") == "Guard the null case in parse()."
            # The third review knows what it asked the second time.
            third = script.inputs_of("t-review")[2]
            assert third.previous_run is not None and third.previous_run.attempt == 2

            pending = (await handle.query("status"))["pending_request"]
            await handle.signal(
                "human_decision",
                {"approved": True, "kind": "approval", "decided_by": "marie", "request_id": pending},
            )
            await _wait_state(handle, "abandoned")
            await handle.result()
            await _replay_and_archive(handle, "wi-send-back-after-changes-requested-S101-04.json")
    assert (await _ticket(setup)).state == "abandoned"


async def test_the_measured_outputs_reach_a_restarted_interpreter(setup: Fixture) -> None:
    """`load_context` reads the last run's measured outputs back, and drops an agent's value under their
    names, as the interpreter did when it took the result."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow
    from tranibor_orchestrator.activities.interpretation import load_context

    result = stage_result(
        "fixed", outputs={"changed_code": True, "note": "x"}, evidence=_measured(code=False, docs=True)
    )
    async with session_scope(orgs="*") as session:
        session.add(
            Run(
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                transition_id="t-address",
                stage_role="address_review",
                attempt=1,
                status="succeeded",
                ended_at=utcnow(),
                result=result.model_dump(mode="json", by_alias=True),
            )
        )
    context = await load_context({"project_id": setup.project_id, "work_item_id": setup.work_item_id})
    assert context["last_outputs"] == {"note": "x", "changed_code": False, "changed_docs": True}
