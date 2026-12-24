# SPDX-License-Identifier: Apache-2.0
"""A test that empties the registries of the API's seams takes nothing from the tests after it (#3243,
`conftest.py`)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from fastapi import APIRouter
from tranibor_api import extensions


def _router(path: str) -> APIRouter:
    """A router of its own: two empty ones are equal, and would be declared once."""
    router = APIRouter()
    router.add_api_route(path, lambda: None)
    return router


def _item(_facts: Any) -> list[Any]:
    return []


async def _check(_session: Any, _request: Any) -> None:
    return None


def test_a_reset_leaves_what_an_extension_declared(
    declared_extensions_kept: Callable[[], AbstractContextManager[None]],
) -> None:
    router, own = _router("/declared"), _router("/own")
    gesture = next(iter(extensions.GESTURES))
    with declared_extensions_kept():
        try:
            extensions.declare_router(router)
            extensions.declare_readiness_item("test.item", _item, plugin="test")
            extensions.declare_gesture_check(gesture, "test.check", _check)
            with declared_extensions_kept():
                extensions.reset()
                assert router not in extensions.declared_routers()
                extensions.declare_router(own)
            assert extensions.declared_routers().index(router) < extensions.declared_routers().index(own)
            assert _item in extensions.readiness_items()
            assert extensions._GESTURE_CHECKS[gesture]["test.check"] is _check
        finally:
            extensions.reset()  # this test's own declarations stay in no registry: what was there comes back
    assert router not in extensions.declared_routers()
    assert own not in extensions.declared_routers()
