# SPDX-License-Identifier: Apache-2.0
"""A test that empties the registry of effects takes none from the tests after it (`conftest.py`)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from tranibor_api import effects


async def _done(_ctx: Any, _params: dict[str, Any]) -> dict[str, Any]:
    return {}


def test_a_reset_leaves_the_effects_an_extension_declared(
    declared_effects_kept: Callable[[], AbstractContextManager[None]],
) -> None:
    effects.declare_effect("test.extension", _done, policy="forbidden")
    try:
        with declared_effects_kept():
            effects.declare_effect("test.own", _done)
            effects.reset()
            assert "test.extension" not in effects.declared_effects()
        assert effects._EFFECTS["test.extension"] is _done
        assert effects.effect_policy("test.extension") == "forbidden"
        assert "test.own" not in effects.declared_effects(), "what the test itself declared stays removed"
    finally:
        effects._EFFECTS.pop("test.extension", None)
        effects._POLICIES.pop("test.extension", None)
