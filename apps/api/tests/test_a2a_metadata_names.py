# SPDX-License-Identifier: Apache-2.0
"""The A2A door's own metadata block, under its new key only since 0.32.0 (ADR 0226, R9c).

A caller names the skill under `metadata.tranibor.skill`; the former key was read until 0.31.x and names no
skill any more. What the door writes is covered by `test_a2a_inbound.py`.
"""

from __future__ import annotations

from typing import Any, cast

import pytest
from tranibor_api.a2a.door import Fault, Skill, _pick_skill

SERVED = [
    Skill(id="billing/ship", project=cast(Any, None), workflow="ship", description="", input_modes=[]),
    Skill(id="billing/fix", project=cast(Any, None), workflow="fix", description="", input_modes=[]),
]


def test_the_skill_is_read_under_the_new_key() -> None:
    assert _pick_skill(SERVED, {"tranibor": {"skill": "fix"}}).workflow == "fix"


def test_the_new_key_is_read_when_both_are_sent() -> None:
    both = {"tranibor": {"skill": "ship"}, "choregos": {"skill": "fix"}}
    assert _pick_skill(SERVED, both).workflow == "ship"


@pytest.mark.parametrize("key", ["choregos", "acme"], ids=["former", "other"])
def test_a_block_under_another_key_names_no_skill(key: str) -> None:
    with pytest.raises(Fault):
        _pick_skill(SERVED, {key: {"skill": "fix"}})
