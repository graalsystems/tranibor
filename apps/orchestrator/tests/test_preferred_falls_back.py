"""#2664 (ADR 0262 §9): a `preferred` run nobody's runner claims runs again on the platform.

`preferred` waits `prefer_wait_minutes` for the work owner's runner, then the platform. The offer's bound
closed the run `queue_timeout` and the stage with it: the work item went to a person, and the platform was
never tried. Behind the `preferred-falls-back-to-the-platform` marker, `collect_spend` answers `falls_back:
platform` for a run whose offer is confirmed withdrawn unclaimed, and the interpreter runs the stage again at
once, its attempt given back, telling the next preparation so (`runner_unclaimed`): placement puts that run on
the platform, on the gateway. A history recorded before the marker never asks it: no run of it had that
answer.

The work item is Ada's, in her personal space, her runner online; the deployment is a hosted one (the
platform's executor beside the outpost's). Her runner sees the offer and no machine of hers claims it."""

from __future__ import annotations

import base64
import json
import pathlib
from typing import Any

import pytest
from tranibor_adapters.executor.outpost_runs import EXPIRED, OfferSeen
from tranibor_adapters.fakes.outpost_runs import FakeRunOffers
from tranibor_testkit.interpreter import start, wait_state
from tranibor_testkit.workflows import use_workflow

from .conftest import Fixture, recording_history, refine_result
from .test_placement import PREFERRED, _run, _scene

pytestmark = pytest.mark.asyncio

HISTORIES = pathlib.Path(__file__).resolve().parents[3] / "tests" / "replay" / "histories"
#: The marker, by its id: a patch id is never renamed, and a history holds it by this name.
MARKER = "preferred-falls-back-to-the-platform"
ARCHIVED = "wi-preferred-falls-back-to-the-platform-2664.json"


class _NobodyClaims(FakeRunOffers):
    """Offers no machine claims: each expires by its own bound at the second look, once `start_run` has seen
    it waiting."""

    def __init__(self) -> None:
        super().__init__()
        self.looks: dict[str, int] = {}

    async def status(self, outpost_id: str, run_id: str) -> OfferSeen | None:
        self.looks[run_id] = self.looks.get(run_id, 0) + 1
        if self.looks[run_id] == 2 and run_id in self.offers:
            self.expire(run_id)
        return await super().status(outpost_id, run_id)


class _History:
    """An archived history's events, read as `_patches` reads a live one."""

    def __init__(self, events: list[dict[str, Any]]) -> None:
        self.events = events

    def to_json(self) -> str:
        return json.dumps({"events": self.events})


def _patches(history: Any) -> list[str]:
    """The patch ids a history's markers hold."""
    return [
        json.loads(base64.b64decode(payload["data"]))["id"]
        for event in json.loads(history.to_json())["events"]
        if event["eventType"] == "EVENT_TYPE_MARKER_RECORDED"
        for payload in event["markerRecordedEventAttributes"]["details"]
        .get("patch-data", {})
        .get("payloads", [])
    ]


async def _played(
    setup: Fixture, temporal_env: Any, worker_factory: Any, until: str = "awaiting_spec_approval"
) -> tuple[Any, list[str], Any]:
    """The work item's refinement on Ada's runner, `preferred`, with nobody's machine claiming it, played
    until the work item is `until`. Returns the workflow's history, where each run that ran on the platform
    ran (`executed_at`, credential) and the offers."""
    from tranibor_adapters.executor.outpost_runs import OutpostRunExecutor
    from tranibor_adapters.executor.placed import PlacedRunExecutor
    from tranibor_contracts import StageInput, StageResult

    await _scene(setup, ada_runner="online", bob_runner=None, personal_runner=PREFERRED)
    await use_workflow(setup)
    ran: list[str] = []

    async def run(stage_input: StageInput) -> StageResult:
        row = await _run(stage_input.run_id)
        ran.append(f"{row.executed_at}/{row.credential}")
        return refine_result("spec")

    platform = setup.adapters.executor
    platform.handler = run
    offers = _NobodyClaims()
    setup.adapters.executor = PlacedRunExecutor(platform=platform, runner=OutpostRunExecutor(offers))
    async with worker_factory():
        handle = await start(temporal_env, setup)
        await wait_state(handle, until)
        await handle.signal("control", {"action": "stop"})
        await handle.result()
        history = await handle.fetch_history()
    return history, ran, offers


async def test_the_stage_nobody_s_runner_claims_runs_again_on_the_platform(
    setup: Fixture, temporal_env: Any, worker_factory: Any
) -> None:
    """The offer expired unclaimed: the refinement runs again at once on the platform, on the gateway, and
    the work item goes on as though it had been placed there; the offer stays expired, so the step ran in
    one place only. The history asks the marker, replays, and is archived."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    history, ran, offers = await _played(setup, temporal_env, worker_factory)

    [offered] = {offer.run_id for offer in offers.asked}
    assert offers.offers[offered].state == EXPIRED
    closed = await _run(offered)
    assert closed.executed_at.startswith("outpost:") and closed.result["reason"] == "queue_timeout"
    assert ran == ["platform/gateway"], "the step ran once, on the platform"
    assert MARKER in _patches(history)
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    if recording_history():
        target = HISTORIES / ARCHIVED
        target.write_text(json.dumps(json.loads(history.to_json()), indent=1) + "\n", encoding="utf-8")


async def test_a_history_from_before_the_marker_closes_the_stage_as_it_did(
    setup: Fixture, temporal_env: Any, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Played as the code before the marker played it, the unclaimed offer ended the stage: nothing ran on the
    platform. That history replays unchanged against the code of today."""
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows
    from tranibor_orchestrator.workflows import interpreter

    real = interpreter.workflow.patched
    monkeypatch.setattr(
        interpreter.workflow, "patched", lambda marker: False if marker == MARKER else real(marker)
    )
    history, ran, offers = await _played(setup, temporal_env, worker_factory, until="needs_human")
    monkeypatch.undo()
    assert interpreter.workflow.patched is real

    assert ran == [], "nothing ran on the platform"
    assert offers.asked and all(seen.state == EXPIRED for seen in offers.offers.values())
    assert MARKER not in _patches(history)
    await Replayer(workflows=all_workflows()).replay_workflow(history)
    assert interpreter.PREFERRED_FALLS_BACK_TO_THE_PLATFORM == MARKER


async def test_the_archived_history_asked_the_marker() -> None:
    """`tests/replay/test_replay.py` replays the archived history against the code of today; it is what its
    name says: the marker was asked, and the step's second run was prepared told its offer went unclaimed."""
    events = json.loads((HISTORIES / ARCHIVED).read_text(encoding="utf-8"))["events"]
    prepared = [
        json.loads(
            base64.b64decode(event["activityTaskScheduledEventAttributes"]["input"]["payloads"][0]["data"])
        )
        for event in events
        if event["eventType"] == "EVENT_TYPE_ACTIVITY_TASK_SCHEDULED"
        and event["activityTaskScheduledEventAttributes"]["activityType"]["name"] == "prepare_stage"
    ]
    assert MARKER in _patches(_History(events))
    assert [plan.get("runner_unclaimed", False) for plan in prepared] == [False, True]
