# SPDX-License-Identifier: Apache-2.0
"""The API's routes, built once per process instead of once per test.

Each test of the API has its own application, and FastAPI resolves an included router's routes (their
signatures, dependencies and schemas) on the application's first request: half a second and more, paid by
every test, some 40 % of the suite's time when it was measured (2026-12-14). The routers are module-level:
what is resolved for one application is what the next would resolve, but for `dependency_overrides`, which
belong to the application. So a resolved route is kept on its route, and reads the overrides of the
application that serves the request.

It replaces two private methods of FastAPI's `_IncludedRouter`: `apps/api/tests/test_kept_routes.py`
says so if an upgrade moves them. The product is not concerned: it builds one application per process."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import replace
from typing import Any

from fastapi import routing

#: The application whose request is being served.
_serving: ContextVar[Any] = ContextVar("tranibor_testkit_serving", default=None)
_KEPT = "_tranibor_testkit_resolved"


class _ServingApp:
    """What a kept route takes for its application: the overrides are read off the one that serves."""

    @property
    def dependency_overrides(self) -> dict[Any, Any]:
        return getattr(_serving.get(), "dependency_overrides", {})


_SERVING_APP = _ServingApp()
_installed: list[bool] = []


def keep_routes() -> None:
    """Keep the resolved routes of the applications this process builds from here on."""
    if _installed:
        return
    _installed.append(True)
    included: Any = routing._IncludedRouter
    build, handle = included._build_effective_context, included._handle_selected

    def kept_context(self: Any, route: Any) -> Any:
        if not isinstance(route, routing.APIRoute):
            return build(self, route)
        # Compared as a whole: the same router included with another prefix or dependency is another route.
        context = replace(self.include_context, dependency_overrides_provider=_SERVING_APP)
        kept: list[tuple[Any, Any]] = route.__dict__.setdefault(_KEPT, [])
        for known, resolved in kept:
            if known == context:
                return resolved
        own, self.include_context = self.include_context, context
        try:
            resolved = build(self, route)
        finally:
            self.include_context = own
        kept.append((context, resolved))
        return resolved

    async def handle_selected(self: Any, scope: Any, receive: Any, send: Any) -> None:
        token = _serving.set(self.include_context.dependency_overrides_provider)
        try:
            await handle(self, scope, receive, send)
        finally:
            _serving.reset(token)

    included._build_effective_context = kept_context
    included._handle_selected = handle_selected
