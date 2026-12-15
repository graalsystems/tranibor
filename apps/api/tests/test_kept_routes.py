# SPDX-License-Identifier: Apache-2.0
"""The suite resolves the API's routes once per process (`tranibor_testkit.kept_routes`), and an application
still answers with its own dependency overrides."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import APIRouter, Depends, FastAPI, routing
from httpx import ASGITransport, AsyncClient

router = APIRouter()


def who() -> str:
    return "nobody"


@router.get("/who")
def read(name: str = Depends(who)) -> dict[str, str]:
    return {"name": name}


def _app(prefix: str = "/a", **overrides: Any) -> FastAPI:
    app = FastAPI()
    app.include_router(router, prefix=prefix)
    if "name" in overrides:
        app.dependency_overrides[who] = lambda: overrides["name"]
    return app


async def _get(app: FastAPI, path: str) -> Any:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(path)
    return response.json() if response.status_code == 200 else response.status_code


async def test_the_second_application_resolves_no_route_again(monkeypatch: pytest.MonkeyPatch) -> None:
    resolved: list[Any] = []
    original = routing._EffectiveRouteContext.from_api_route.__func__  # type: ignore[attr-defined]

    def counted(cls: Any, **kwargs: Any) -> Any:
        resolved.append(kwargs["original_route"])
        return original(cls, **kwargs)

    monkeypatch.setattr(routing._EffectiveRouteContext, "from_api_route", classmethod(counted))
    assert await _get(_app("/once"), "/once/who") == {"name": "nobody"}
    assert len(resolved) == 1
    assert await _get(_app("/once"), "/once/who") == {"name": "nobody"}
    assert len(resolved) == 1, "FastAPI resolves the routes again: the suite is slow again"


async def test_each_application_keeps_its_overrides() -> None:
    plain, ada, grace = _app(), _app(name="ada"), _app(name="grace")
    assert await _get(ada, "/a/who") == {"name": "ada"}
    assert await _get(plain, "/a/who") == {"name": "nobody"}
    assert await _get(grace, "/a/who") == {"name": "grace"}
    assert await _get(ada, "/a/who") == {"name": "ada"}


async def test_the_same_router_under_another_prefix_is_another_route() -> None:
    assert await _get(_app("/a"), "/a/who") == {"name": "nobody"}
    assert await _get(_app("/b"), "/b/who") == {"name": "nobody"}
    assert await _get(_app("/b"), "/a/who") == 404
