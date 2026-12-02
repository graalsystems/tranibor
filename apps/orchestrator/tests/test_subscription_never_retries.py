"""A subscription signed out or at its limit stops for its person, and is never retried (S89-23, ADR 0241 §8).

A run on its person's own subscription has no gateway: when its vendor's CLI is signed out, or its plan is at
its usage limit, the runner ends it `subscription_login_required` or `subscription_limit` (S89-22, and
`tranibor_runner.budget` for the limit). A retry would meet the same sign-in, or the same limit; moving the
run to the organisation's gateway would change who pays. Behind the `subscription-never-retries` marker the
stage goes to its person after ONE run, with a request that names the remedy: sign in again on their runner,
or replay the stage once the plan resets, at the time the CLI's words give when they give one. A history
recorded before the marker replays unchanged: its stage was retried, and its replay retries it the same way.
"""

from __future__ import annotations

import base64
import json
import pathlib
from typing import Any

import pytest
from tranibor_contracts import StageInput, StageResult, StageStatus
from tranibor_contracts.enums import RunCredential
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, recording_history
from .test_interpreter import _runs, _wait_state, _wait_until, start

pytestmark = pytest.mark.asyncio

ROOT = pathlib.Path(__file__).resolve().parents[3]
HISTORIES = ROOT / "tests" / "replay" / "histories"
#: The S89-07 spike's reading of the pinned packages: the CLI's words for a usage limit and for a sign-out.
FIXTURE = json.loads(
    (ROOT / "packages" / "runner" / "tests" / "fixtures" / "subscription" / "from_source.json").read_text(
        encoding="utf-8"
    )
)
#: The marker, by its id: a patch id is never renamed, and a history holds it by this name.
MARKER = "subscription-never-retries"
#: A synthetic usage-limit message as Claude Code writes it: one of the SDK's prefixes, then when it resets.
LIMIT = f"{FIXTURE['usage_limit']['prefixes'][0]} limit · resets 3pm (Europe/Paris)"
SIGNED_OUT = FIXTURE["signed_out"]["result_texts"][-1]
#: What its person runs on their own machine to sign in again (ADR 0241 §4).
SIGN_IN = ("claude setup-token", "tranibor-outpost personal login claude")


def ended(reason: str, said: str) -> StageResult:
    """A subscription run's result as the runner posts it: failed, its reason, the CLI's words."""
    return StageResult(
        status=StageStatus.FAILED,
        reason=reason,
        summary=f"the vendor's CLI stopped the run on your subscription: {said}",
    )


async def on_its_person_s_subscription(run_id: str) -> None:
    """The run's row as placement leaves a run on its person's subscription (ADR 0241 §1): only such a run's
    result keeps a subscription stop once the platform reads it (`_closed`, `post_result`)."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = await session.get(Run, run_id)
        assert row is not None
        row.credential = RunCredential.SUBSCRIPTION


def every_run_ends(setup: Fixture, result: StageResult) -> list[str]:
    """Each run the fake executor starts, on its person's subscription, ends with `result`: a retry would meet
    the same sign-out, the same limit. The ids of the runs started, in order."""
    started: list[str] = []

    async def run(stage_input: StageInput) -> StageResult:
        started.append(stage_input.run_id)
        await on_its_person_s_subscription(stage_input.run_id)
        return result

    setup.adapters.executor.handler = run
    return started


async def _requests(setup: Fixture) -> list[dict[str, Any]]:
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (
            await session.execute(select(HumanRequest).where(HumanRequest.work_item_id == setup.work_item_id))
        ).scalars()
        return [dict(row.payload or {}) for row in rows]


async def _state_reasons(setup: Fixture) -> list[str]:
    from sqlalchemy import select
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import EventType

    async with session_scope() as session:
        rows = (
            await session.execute(
                select(Event).where(
                    Event.work_item_id == setup.work_item_id,
                    Event.type == str(EventType.WORKITEM_STATE_CHANGED),
                )
            )
        ).scalars()
        return [str((row.payload or {}).get("reason", "")) for row in rows]


def _asked(events: list[dict[str, Any]]) -> set[str]:
    """The patch ids a history's markers hold."""
    return {
        json.loads(base64.b64decode(payload["data"]))["id"]
        for event in events
        if event["eventType"] == "EVENT_TYPE_MARKER_RECORDED"
        for payload in event["markerRecordedEventAttributes"]["details"]
        .get("patch-data", {})
        .get("payloads", [])
    }


def _record(name: str, history: Any) -> None:
    if recording_history():
        target = HISTORIES / name
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_a_usage_limit_parks_the_work_item_after_one_run(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """`t-refine` allows two attempts and its failure goes back to `inbox`. At its limit, the work item
    waits in `needs_human` after one run, and its person is asked to replay the stage once the plan resets,
    at the time the CLI's words give."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    await use_workflow(setup)
    started = every_run_ends(setup, ended("subscription_limit", LIMIT))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "its person is asked", lambda s: s["pending_request"])
        assert await _runs(setup) == 1 and len(started) == 1, "a usage limit is never retried"
        status = await handle.query("status")
        assert status["attempts"] == {"t-refine": 1} and not status["paused"]
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    [asked] = [request for request in await _requests(setup) if request.get("run_id") == started[0]]
    assert asked["reason"] == "subscription_limit"
    question = str(asked["question"])
    assert "usage limit" in question and "3pm (Europe/Paris)" in question, question
    assert "replay the stage" in question.lower(), question
    assert "gateway" in question, "it says the run is not moved to the organisation's gateway"
    assert LIMIT in str(asked["summary"])
    assert any(reason.startswith("subscription_limit") for reason in await _state_reasons(setup))

    await Replayer(workflows=all_workflows()).replay_workflow(history)
    _record("wi-subscription-limit-S89-23.json", history)


async def test_signed_out_parks_the_work_item_and_says_how_to_sign_in(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """Signed out, the work item waits after one run, and the request names how its person signs in again on
    their runner: no page of the platform takes a token (ADR 0241 §4)."""
    await use_workflow(setup)
    started = every_run_ends(setup, ended("subscription_login_required", SIGNED_OUT))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "its person is asked", lambda s: s["pending_request"])
        assert await _runs(setup) == 1 and len(started) == 1, "a sign-out is never retried"
        await handle.signal("control", {"action": "stop"})
        await handle.result()

    [asked] = [request for request in await _requests(setup) if request.get("run_id") == started[0]]
    assert asked["reason"] == "subscription_login_required"
    question = str(asked["question"])
    assert all(command in question for command in SIGN_IN), question
    assert "resets" not in question, "a sign-out is no limit"
    assert any(reason.startswith("subscription_login_required") for reason in await _state_reasons(setup))


async def test_a_history_from_before_the_marker_replays_unchanged(
    setup: Fixture, temporal_env: Any, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Played as the code before the marker played it, the limit was a failed attempt and the stage was
    retried. Replayed against the code of today, that history takes the same decisions: the marker is not in
    it, so the old path is played again. The archived one was recorded by the interpreter without the marker
    at all (this test, run with `TRANIBOR_RECORD_HISTORY=1` on the parent commit's interpreter, records
    before its last assertion); `tests/replay/test_replay.py` replays it."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows
    from tranibor_orchestrator.workflows import interpreter

    real = interpreter.workflow.patched
    monkeypatch.setattr(
        interpreter.workflow, "patched", lambda marker: False if marker == MARKER else real(marker)
    )
    await use_workflow(setup)
    every_run_ends(setup, ended("subscription_limit", LIMIT))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        assert await _runs(setup) == 2, "before the marker, a limit was retried"
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    monkeypatch.undo()
    assert interpreter.workflow.patched is real
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    _record("wi-subscription-limit-before-the-marker-S89-23.json", history)
    assert interpreter.SUBSCRIPTION_NEVER_RETRIES == MARKER


@pytest.mark.parametrize(
    ("name", "markers", "runs"),
    [
        ("wi-subscription-limit-S89-23.json", {MARKER}, 1),
        ("wi-subscription-limit-before-the-marker-S89-23.json", set(), 2),
    ],
)
async def test_the_archived_histories_are_what_they_say(name: str, markers: set[str], runs: int) -> None:
    """`tests/replay/test_replay.py` replays both archived histories against the code of today. Each is what
    its name says: the one recorded with the marker asked it and ran the stage once; the one recorded before
    it never asked it and ran the stage twice, the limit retried as a failed attempt."""
    events = json.loads((HISTORIES / name).read_text(encoding="utf-8"))["events"]
    asked = _asked(events)
    started = [
        event
        for event in events
        if event["eventType"] == "EVENT_TYPE_ACTIVITY_TASK_SCHEDULED"
        and event["activityTaskScheduledEventAttributes"]["activityType"]["name"] == "start_run"
    ]
    assert asked & {MARKER} == markers and len(started) == runs, (name, sorted(asked), len(started))


def _escalating_elsewhere(source: str) -> str:
    """`t-refine`'s failures escalate to `refining`, an agent's state, instead of `needs_human`."""
    escalation = "on_fail: { to: inbox, max_attempts: 2, escalate_to: needs_human }"
    assert source.count(escalation) == 1
    return source.replace(escalation, "on_fail: { to: inbox, max_attempts: 2, escalate_to: refining }")


def _nowhere_to_go(source: str) -> str:
    """No question state, and `t-refine` has no retry policy: its failures escalate nowhere."""
    question = "    on_question: needs_human\n"
    retry = "    on_fail: { to: inbox, max_attempts: 2, escalate_to: needs_human }\n"
    assert source.count(question) == 1 and source.count(retry) == 1
    return source.replace(question, "").replace(retry, "")


async def test_a_workflow_that_escalates_to_an_agent_still_asks_its_person(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The question state comes first, as for a budget: a workflow whose failures escalate to an agent's
    state would otherwise run the stage again by another name (`t-refine-again`), on the same limit."""
    from tranibor_testkit.workflows import CORE_SIMPLE

    await use_workflow(setup, _escalating_elsewhere(CORE_SIMPLE))
    started = every_run_ends(setup, ended("subscription_limit", LIMIT))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "its person is asked", lambda s: s["pending_request"])
        assert await _runs(setup) == 1 and len(started) == 1, "never run again by another transition"
        await handle.signal("control", {"action": "stop"})
        await handle.result()

    [asked] = [request for request in await _requests(setup) if request.get("run_id") == started[0]]
    assert asked["reason"] == "subscription_limit"


async def test_without_a_question_state_an_escalation_to_an_agent_holds_paused(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """No question state, and `t-refine`'s failures escalate to `refining`, where `t-refine-again`, an agent's
    step, starts by itself: going there would run the stage again by another name, at once, on the same
    limit (nothing refuses it, as a reservation refuses a run over budget). The work item holds where it is,
    paused, after one run."""
    from tranibor_testkit.workflows import CORE_SIMPLE

    source = _escalating_elsewhere(CORE_SIMPLE)
    assert source.count("    on_question: needs_human\n") == 1
    await use_workflow(setup, source.replace("    on_question: needs_human\n", ""))
    started = every_run_ends(setup, ended("subscription_limit", LIMIT))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_until(
            handle,
            "the work item holds, paused, or went on",
            lambda s: s["paused"] or s["state"] == "needs_human",
        )
        status = await handle.query("status")
        assert await _runs(setup) == 1 and len(started) == 1, "never run again by another transition"
        assert status["paused"] and status["state"] == "inbox", status
        assert status["attempts"] == {"t-refine": 1}, status
        await handle.signal("control", {"action": "stop"})
        await handle.result()


async def test_a_spent_work_item_budget_still_names_the_subscription_s_remedy(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The run's tools spent the work item's budget, and the subscription's limit stopped the run: the person
    is asked what the limit asks (replay once the plan resets, at the CLI's time), not the budget's request,
    which says nothing of the plan or of signing in again (ADR 0241 §8)."""
    from .test_budget_reservation import _engine, spend

    await use_workflow(setup)
    budget = (await _engine(setup)).budget_ticket("M")
    started: list[str] = []

    async def run(stage_input: StageInput) -> StageResult:
        started.append(stage_input.run_id)
        await on_its_person_s_subscription(stage_input.run_id)
        await spend(setup, 2 * budget + 1.0, kind="tool")
        return ended("subscription_limit", LIMIT)

    setup.adapters.executor.handler = run
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        await _wait_until(handle, "its person is asked", lambda s: s["pending_request"])
        assert len(started) == 1, "never retried"
        await handle.signal("control", {"action": "stop"})
        await handle.result()

    [asked] = [request for request in await _requests(setup) if request.get("run_id") == started[0]]
    assert asked.get("reason") == "subscription_limit", asked
    assert "3pm (Europe/Paris)" in str(asked["question"]), asked


@pytest.mark.parametrize("credential", [None, "gateway", "subscription"])
async def test_a_journaled_subscription_stop_is_believed_for_a_subscription_run_only(
    setup: Fixture, credential: str | None
) -> None:
    """The runner's post failed, and the run's journal holds a result that ends it at its plan's limit: read
    from there (#410), it is believed for a run on its person's subscription only, as a posted result is
    (`post_result`). Any other run's loses the reason, and its stage fails as any failure does."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    from .test_result_from_journal import _await, _journal, _started_run, _TektonWithoutUpload

    setup.adapters.executor = _TektonWithoutUpload()
    run_id = await _started_run(setup)
    async with session_scope() as session:
        row = await session.get(Run, run_id)
        assert row is not None
        row.credential = credential
    stopped = ended("subscription_limit", LIMIT)
    await _journal(run_id, {"stage_result": stopped.model_dump(mode="json", by_alias=True)})

    outcome = await _await(setup, run_id)

    kept = "subscription_limit" if credential == "subscription" else None
    assert outcome["status"] == "finished", outcome
    assert StageResult.model_validate(outcome["result"]).reason == kept, outcome["result"]
    async with session_scope() as session:
        row = await session.get(Run, run_id)
        assert row is not None and row.result is not None and row.result["reason"] == kept, row.result


async def test_a_stage_without_a_subscription_stop_never_asks_the_marker(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The condition first, `patched` next: a stage that failed for an ordinary reason leaves no
    `subscription-never-retries` marker in its history. Asked at every stage end, the marker would be
    remembered `False` by a workflow started before the deploy and replayed past an ordinary stage, and that
    workflow's later subscription stops would be retried."""
    await use_workflow(setup)
    started = every_run_ends(
        setup, StageResult(status=StageStatus.FAILED, reason="invalid_result", summary="no result written")
    )
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_state(handle, "needs_human")
        assert len(started) == 2, "an ordinary failure is retried as before"
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()

    asked = _asked(json.loads(history.to_json())["events"])
    assert "declared-outputs-required" in asked, sorted(asked)
    assert MARKER not in asked, sorted(asked)


async def test_with_nowhere_to_go_the_work_item_holds_paused(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """Without a question state or an escalation, the work item holds where it is, paused, after one run:
    going on would replay the stage on the same limit."""
    from tranibor_testkit.workflows import CORE_SIMPLE

    await use_workflow(setup, _nowhere_to_go(CORE_SIMPLE))
    started = every_run_ends(setup, ended("subscription_login_required", SIGNED_OUT))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await _wait_until(handle, "the work item holds, paused", lambda s: s["paused"])
        status = await handle.query("status")
        assert status["state"] == "inbox" and status["attempts"] == {"t-refine": 1}, status
        assert await _runs(setup) == 1 and len(started) == 1, "a sign-out is never retried"
        await handle.signal("control", {"action": "stop"})
        await handle.result()


async def test_the_request_names_when_the_plan_resets_only_when_the_cli_says_so() -> None:
    """The reset time is the CLI's when its words give one; without them, the request does not invent one."""
    from tranibor_core.subscription_stop import resets_at, subscription_question

    assert resets_at(LIMIT) == "3pm (Europe/Paris)"
    assert resets_at("Claude usage limit reached. Your limit will reset at 5pm (America/New_York).") == (
        "5pm (America/New_York)"
    )
    assert resets_at(FIXTURE["usage_limit"]["prefixes"][1] + " weekly limit") is None
    # Each message the pinned CLI writes (read from its source, the S89-07 fixture): the time is what follows
    # " · resets ", up to the next separator, its time zone included.
    for said in FIXTURE["usage_limit"]["resets"]["messages"]:
        when = said.split(" · resets ", 1)[1].split(" · ", 1)[0]
        assert resets_at(said) == when, said
        assert f"It resets {when}: replay the stage then." in subscription_question(
            ended("subscription_limit", said)
        )
    # Only a time takes the platform's voice: a link, or any other words, is no reset time; nor is a shape the
    # CLI never writes.
    for forged in [
        "You've hit your limit · resets at https://x.example/login",
        "You've hit your limit · resets https://x.example/login",
        "You've hit your limit · resets at x.example/claude to sign in",
        "You've hit your limit · resets 3pm (see https://x.example)",
        "You've hit your limit · resets once you sign in at the help desk",
        "You've hit your limit · resets at <a href=x>3pm</a>",
        "You've hit your limit · resets in 2 hours",
        "You've hit your limit · resets Monday at the help desk",
    ]:
        assert resets_at(forged) is None, forged
        question = subscription_question(ended("subscription_limit", forged))
        assert "x.example" not in question and "help desk" not in question, question
        assert "Replay the stage once your plan allows it." in question, question
    without = subscription_question(ended("subscription_limit", "You're out of extra usage"))
    assert "usage limit" in without and "resets" not in without and "replay the stage" in without.lower()
    # After the stop's words, the runner writes " — " and the agent's own summary when the agent wrote one
    # before the stop: a time there is the agent's, never the plan's, whether the CLI's words give one or not.
    agents = " — All is well; the nightly export resets 9am. — the repository's tests fail"
    for said, when in [("You're out of extra usage", None), (LIMIT, "3pm (Europe/Paris)")]:
        stop = f"your subscription is at its usage limit: {said}{agents}"
        assert resets_at(stop) == when, stop
        question = subscription_question(ended("subscription_limit", stop))
        assert "9am" not in question, question
    with_time = subscription_question(ended("subscription_limit", LIMIT))
    assert "resets 3pm (Europe/Paris)" in with_time
