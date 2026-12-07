# SPDX-License-Identifier: Apache-2.0
"""The subject of a conversation turn's run token, `turn-{conversation}-{n}` (S89-35)."""

from __future__ import annotations

import pytest
from tranibor_core.hosted import parse_turn_run_id, turn_run_id


def test_a_turn_subject_reads_back_with_a_conversation_id_that_has_dashes() -> None:
    conversation = "096206cc-a293-4259-a6d4-18a0cf248856"
    assert turn_run_id(conversation, 3) == f"turn-{conversation}-3"
    assert parse_turn_run_id(turn_run_id(conversation, 12)) == (conversation, 12)


@pytest.mark.parametrize(
    "subject", ["session-abc", "abc-1", "turn-abc", "turn-abc-0", "turn-abc-x", "turn--1"]
)
def test_nothing_else_is_a_turn_subject(subject: str) -> None:
    assert parse_turn_run_id(subject) is None
