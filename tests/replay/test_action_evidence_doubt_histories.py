"""What the archive holds of an effect's wait that ends in doubt (S112-65, ADR 0394 §6).

`test_replay.py` replays every archived history against the current code. This says what these prove,
so that none can be swapped for one that proves less:

- `action-evidence-doubt-S112-65` (the evidence says doubt) and `action-evidence-silence-doubt-S112-65`
  (silence declared a doubt): the branch, under its marker, with no compensation;
- `action-evidence-late-proof-S112-65`: a proof that reached the workflow while the doubt was recorded;
- `action-evidence-silence-before-the-patch-S112-65`: recorded by the code before the change. The effect
  waited in vain and declared a doubt that code did not read: it compensated, and replays only while the
  branch stays behind `workflow.patched`.
"""

from __future__ import annotations

import pytest

from .test_action_in_doubt_histories import _events, _patches, _scheduled

MARKER = "action-evidence-doubt"
RECORDED = ["load_action", "execute_effect", "execute_effect", "mark_awaiting_evidence"]


def test_the_patch_is_declared_under_the_id_the_archive_holds() -> None:
    from tranibor_orchestrator.workflows import action

    assert action.EVIDENCE_DOUBT_PATCH == MARKER, "a patch id is never renamed: histories hold it"


@pytest.mark.parametrize(
    ("name", "then"),
    [
        ("action-evidence-doubt-S112-65", []),
        ("action-evidence-silence-doubt-S112-65", []),
        ("action-evidence-late-proof-S112-65", ["settle_late_evidence"]),
    ],
)
def test_a_doubt_is_archived_under_its_marker_and_compensates_nothing(name: str, then: list[str]) -> None:
    events = _events(name)
    assert MARKER in _patches(events)
    assert [activity for activity, _ in _scheduled(events)] == [
        *RECORDED,
        "doubt_effect",
        "close_action",
        *then,
    ]


def test_a_silence_recorded_before_the_change_took_the_failure_branch() -> None:
    events = _events("action-evidence-silence-before-the-patch-S112-65")
    assert MARKER not in _patches(events)
    scheduled = _scheduled(events)
    assert [activity for activity, _ in scheduled] == [
        *RECORDED,
        "compensate_effect",
        "compensate_effect",
        "close_action",
    ]
    assert scheduled[-1][1]["status"] == "failed"
