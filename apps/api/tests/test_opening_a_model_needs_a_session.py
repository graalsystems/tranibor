# SPDX-License-Identifier: Apache-2.0
"""Opening a model is a person's gesture, as approving a request for it is (ADR 0384).

An administrator's API token could enable a model or grant it to a project, and so give itself what it may
not approve. Each way of opening one is refused to it; closing one is not. A deployment that sets its
catalogue with a script says so (`TRANIBOR_TOKENS_MAY_OPEN_MODELS`).
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient, Response
from tranibor_api.config import Settings, get_settings
from tranibor_api.db.models import ModelCatalogueRow
from tranibor_api.db.models.gateway import ModelCatalogueGrantRow

from .egress_support import ORG
from .test_agent_release_channels import token_client
from .test_model_requests import _all, _ask, _entry

MODELS = f"{ORG}/models"


async def _settings(client: AsyncClient, mode: str) -> Response:
    return await client.put(f"{MODELS}/settings", json={"mode": mode, "tiers": {}})


async def _open(client: AsyncClient, way: str, entry: str) -> Response:
    if way == "enable":
        return await client.patch(f"{MODELS}/{entry}", json={"enabled": True})
    if way == "grant":
        return await client.patch(f"{MODELS}/{entry}", json={"granted_projects": ["billing-api"]})
    if way == "add":
        return await client.post(MODELS, json={"model_name": "acme/new"})
    if way == "mode":
        return await _settings(client, "open")
    return await client.delete(f"{MODELS}/{entry}")


WAYS = ["enable", "grant", "add", "mode", "delete"]


async def _state() -> tuple[list[tuple[str, bool]], int]:
    rows = [(r.model_name, r.enabled) for r in await _all(ModelCatalogueRow)]
    return sorted(rows), len(await _all(ModelCatalogueGrantRow))


@pytest.mark.parametrize("way", WAYS)
async def test_a_token_opens_no_model_and_a_session_does(
    client: AsyncClient, app: Any, admin: str, project: dict[str, Any], way: str
) -> None:
    entry = await _entry()
    assert (await _settings(client, "curated")).status_code == 200
    before = await _state()
    async with await token_client(app, client) as machine:
        refused = await _open(machine, way, entry)
    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "decision_requires_session"
    assert await _state() == before
    assert (await client.get(MODELS)).json()["mode"] == "curated"
    opened = await _open(client, way, entry)
    assert opened.is_success, opened.text


@pytest.mark.parametrize("way", WAYS)
async def test_a_deployment_may_let_its_scripts_open_models(
    client: AsyncClient, app: Any, admin: str, project: dict[str, Any], way: str
) -> None:
    entry = await _entry()
    assert (await _settings(client, "curated")).status_code == 200
    app.dependency_overrides[get_settings] = lambda: Settings(tokens_may_open_models=True)
    try:
        async with await token_client(app, client) as machine:
            opened = await _open(machine, way, entry)
    finally:
        app.dependency_overrides.pop(get_settings, None)
    assert opened.is_success, opened.text


async def test_the_setting_lets_no_token_approve_a_request(
    client: AsyncClient, app: Any, admin: str, project: dict[str, Any]
) -> None:
    asked = (await _ask(client, await _entry())).json()["id"]
    app.dependency_overrides[get_settings] = lambda: Settings(tokens_may_open_models=True)
    try:
        async with await token_client(app, client) as machine:
            refused = await machine.post(f"{MODELS}/requests/{asked}/approve", json={"scope": "project"})
    finally:
        app.dependency_overrides.pop(get_settings, None)
    assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session", refused.text


async def test_a_token_still_closes_a_model_and_repeats_what_is_open(
    client: AsyncClient, app: Any, admin: str, project: dict[str, Any]
) -> None:
    """Closing is never held back, and a script that sends the state already held opens nothing."""
    entry, enabled = await _entry(), await _entry("acme/on", enabled=True)
    assert (await _open(client, "grant", entry)).is_success
    async with await token_client(app, client) as machine:
        for target, body in [
            (enabled, {"enabled": True, "notes": "kept"}),
            (entry, {"granted_projects": ["billing-api"]}),
            (entry, {"granted_projects": []}),
            (enabled, {"enabled": False}),
        ]:
            done = await machine.patch(f"{MODELS}/{target}", json=body)
            assert done.status_code == 200, done.text
        added = await machine.post(MODELS, json={"model_name": "acme/off", "enabled": False})
        assert added.status_code == 201, added.text
        assert (await _settings(machine, "curated")).status_code == 200
    assert await _state() == ([("acme/large", False), ("acme/off", False), ("acme/on", False)], 0)


def test_the_setting_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TRANIBOR_TOKENS_MAY_OPEN_MODELS", raising=False)
    assert Settings().tokens_may_open_models is False
    monkeypatch.setenv("TRANIBOR_TOKENS_MAY_OPEN_MODELS", "true")
    assert Settings().tokens_may_open_models is True
