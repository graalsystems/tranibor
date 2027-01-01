"""The runner's exit codes: each says why a pod died, and a clone cut by the network is its own."""

from __future__ import annotations

import pytest
from tranibor_core.exit_codes import Exit, explanation


@pytest.mark.parametrize("code", list(Exit), ids=lambda code: code.name)
def test_every_exit_code_has_its_own_explanation(code: Exit) -> None:
    assert code.explanation
    assert explanation(int(code)) == code.explanation


def test_the_exit_codes_are_distinct() -> None:
    values = [int(code) for code in Exit]
    assert len(values) == len(set(values)) == len(Exit.__members__)


def test_a_clone_cut_by_the_network_is_not_a_refused_clone() -> None:
    assert int(Exit.CLONE_UNREACHABLE) == 36
    assert Exit.CLONE_UNREACHABLE != Exit.CLONE_FAILED
    assert "could not be reached" in Exit.CLONE_UNREACHABLE.explanation
    assert explanation(36) == Exit.CLONE_UNREACHABLE.explanation
