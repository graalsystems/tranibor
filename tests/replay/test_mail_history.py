# SPDX-License-Identifier: Apache-2.0
"""The reconciliation loop reads mailboxes behind a patch marker (S112-63)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.asyncio

HISTORIES = Path(__file__).parent / "histories"


def _scheduled(history: dict[str, object]) -> list[str]:
    events = history["events"]
    assert isinstance(events, list)
    return [
        e["activityTaskScheduledEventAttributes"]["activityType"]["name"]
        for e in events
        if "activityTaskScheduledEventAttributes" in e
    ]


@pytest.mark.parametrize(
    ("name", "reads_mail"),
    [("reconcile-before-mail-S112-63", False), ("reconcile-mail-S112-63", True)],
)
async def test_a_loop_recorded_before_and_after_the_mail_pass_replays(name: str, reads_mail: bool) -> None:
    """The one from before was recorded by the code before the change, its pass already saying `mail`: only
    the patch marker keeps the replay from scheduling an activity the history never saw."""
    from temporalio.client import WorkflowHistory
    from temporalio.worker import Replayer
    from tranibor_orchestrator.workflows.reconciliation import TrackerReconciliation

    payload = json.loads((HISTORIES / f"{name}.json").read_text(encoding="utf-8"))
    assert ("poll_mailboxes" in _scheduled(payload)) is reads_mail
    await Replayer(workflows=[TrackerReconciliation]).replay_workflow(
        WorkflowHistory.from_json("reconcile-mail", payload)
    )
