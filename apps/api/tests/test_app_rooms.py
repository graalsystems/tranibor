# SPDX-License-Identifier: Apache-2.0
"""The rooms of apps (S112-12): one router per story, wired once, and the right that manages apps."""

from __future__ import annotations

import importlib
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from tranibor_contracts import Role

MODULES = (
    "mine",
    "screens",
    "gestures",
    "signals",
    "pages",
    "speech",
    "device",
    "conversations",
    "public",
    "installations",
    "people",
    "rollouts",
    "exports",
    "usage",
)

#: What every route of a module asks for, by name: the host an app answers on (S112-67), so that a public
#: route added later cannot forget it. Never a sign-in.
ON_EVERY_ROUTE = {"public": ["_of_this_host"]}


@pytest.mark.parametrize("name", MODULES)
def test_each_story_has_a_router_of_its_own(name: str) -> None:
    module = importlib.import_module(f"tranibor_api.routers.apps.{name}")
    assert module.router.tags == ["apps"]
    assert "S112-" in (module.__doc__ or "")
    asked = [getattr(d.dependency, "__name__", "") for d in module.router.dependencies]
    assert asked == ON_EVERY_ROUTE.get(name, []), "a dependency here would reach every route of the module"


async def test_what_a_module_declares_is_served_and_asks_for_no_sign_in_of_its_own(app: Any) -> None:
    """A later story adds a route to its module and nothing else: `main.py` already holds its router. The
    wiring adds no login, so the public routes stay public."""
    from tranibor_api.main import create_app

    added: list[tuple[Any, Any]] = []
    try:
        for name in MODULES:
            router = importlib.import_module(f"tranibor_api.routers.apps.{name}").router

            async def probe(name: str = name) -> str:
                return name

            router.add_api_route(f"/public/apps-probe/{name}", probe, methods=["GET"])
            added.append((router, router.routes[-1]))
        async with AsyncClient(
            transport=ASGITransport(app=create_app()), base_url="http://test"
        ) as anonymous:
            for name in MODULES:
                answer = await anonymous.get(f"/api/v1/public/apps-probe/{name}", params={"org": "any"})
                assert (answer.status_code, answer.json()) == (200, name), name
    finally:
        for router, route in added:
            router.routes.remove(route)


def test_only_the_organisation_s_administrator_manages_apps() -> None:
    from tranibor_api.rbac import ROLE_PERMISSIONS, Permission

    assert Permission.APP_MANAGE == "app:manage"
    holders = {role for role, held in ROLE_PERMISSIONS.items() if Permission.APP_MANAGE in held}
    assert holders == {Role.ORG_ADMIN}
