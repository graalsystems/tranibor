"""The recorded histories of two steps run side by side (S101-05, ADR 0330) replay, and hold what they prove.

`test_replay.py` replays every archived history; this one also reads the two of a `parallel:` group and checks
their shape, so a re-recording that lost the concurrency (the steps played one after the other) is caught: the
`parallel-steps` marker is recorded, and the second step's run is started before the first one's run ends.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest

HISTORIES = Path(__file__).parent / "histories"
RECORDED = ["wi-parallel-steps-join-S101-05.json", "wi-parallel-steps-changes-requested-S101-05.json"]


def _events(name: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = json.loads((HISTORIES / name).read_text(encoding="utf-8"))["events"]
    return events


def _markers(events: list[dict[str, Any]]) -> list[str]:
    found = []
    for event in events:
        if event["eventType"] != "EVENT_TYPE_MARKER_RECORDED":
            continue
        for payloads in event["markerRecordedEventAttributes"]["details"].values():
            found.append(json.loads(base64.b64decode(payloads["payloads"][0]["data"]))["id"])
    return found


def _rounds_of_start_run(events: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """For each round of the group: (how many `start_run` were scheduled, before the first of them ended)."""
    scheduled: dict[str, str] = {}
    rounds: list[tuple[int, int]] = []
    in_flight: set[str] = set()
    started = 0
    for event in events:
        kind = event["eventType"]
        if kind == "EVENT_TYPE_ACTIVITY_TASK_SCHEDULED":
            name = event["activityTaskScheduledEventAttributes"]["activityType"]["name"]
            scheduled[event["eventId"]] = name
            if name == "start_run":
                in_flight.add(event["eventId"])
                started += 1
        elif kind == "EVENT_TYPE_ACTIVITY_TASK_COMPLETED":
            origin = event["activityTaskCompletedEventAttributes"]["scheduledEventId"]
            if origin in in_flight:
                if started:
                    rounds.append((started, len(in_flight)))
                    started = 0
                in_flight.discard(origin)
    return rounds


@pytest.mark.parametrize("name", RECORDED)
async def test_the_history_replays(name: str) -> None:
    from temporalio.client import WorkflowHistory
    from temporalio.worker import Replayer
    from tranibor_orchestrator.extension_parts import all_workflows

    payload = json.loads((HISTORIES / name).read_text(encoding="utf-8"))
    await Replayer(workflows=all_workflows()).replay_workflow(WorkflowHistory.from_json(name, payload))


@pytest.mark.parametrize("name", RECORDED)
def test_the_two_steps_were_started_together(name: str) -> None:
    events = _events(name)
    assert "parallel-steps" in _markers(events)
    rounds = _rounds_of_start_run(events)
    reviews = [r for r in rounds if r[0] == 2]
    assert reviews, f"no round where two runs were started before either start ended: {rounds}"


def test_the_changes_requested_history_holds_two_rounds_of_reviews_and_one_fix() -> None:
    rounds = _rounds_of_start_run(_events(RECORDED[1]))
    assert [count for count, _ in rounds] == [2, 1, 2], rounds
