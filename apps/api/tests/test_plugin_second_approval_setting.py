# SPDX-License-Identifier: Apache-2.0
"""ADR 0287: the second approval of a plugin is a deployment's choice (`TRANIBOR_PLUGIN_SECOND_APPROVAL`).

On (the default) nothing changes. Off, one authorised administrator, an API token included, installs any
plugin alone, and the install says why: nothing is waived silently."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi
from tranibor_api.config import Settings, get_settings

from .test_plugin_single_approval import INSTALL, ORG, _actions, kube

__all__ = ["kube"]

HELLO_INSTALL = INSTALL


def test_the_setting_is_on_by_default_and_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings().plugin_second_approval is True
    monkeypatch.setenv("TRANIBOR_PLUGIN_SECOND_APPROVAL", "false")
    assert Settings().plugin_second_approval is False


@pytest.fixture
def switch(app: Any) -> Iterator[Any]:
    def set_to(value: bool) -> None:
        app.dependency_overrides[get_settings] = lambda: Settings(plugin_second_approval=value)

    yield set_to
    app.dependency_overrides.pop(get_settings, None)


async def _token(client: AsyncClient, app: Any) -> AsyncClient:
    token = (await client.post("/api/v1/me/tokens", json={"name": "ci", "scopes": ["*"]})).json()["token"]
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"Authorization": f"Bearer {token}"}
    )


async def test_on_a_token_install_of_a_server_plugin_still_waits_for_a_second_administrator(
    client: AsyncClient, app: Any, admin: str, kube: FakeKubernetesApi, switch: Any
) -> None:
    switch(True)
    bearer = await _token(client, app)
    pending = await bearer.post(f"{ORG}/plugins/install", json=HELLO_INSTALL)
    assert pending.status_code == 202, pending.text
    assert (await client.get(f"{ORG}/plugins")).json()["items"] == []
    assert "plugin.approval.waived" not in [a for a, _ in await _actions()]


async def test_off_a_token_installs_a_server_plugin_alone_and_the_install_says_why(
    client: AsyncClient, app: Any, admin: str, kube: FakeKubernetesApi, switch: Any
) -> None:
    switch(False)
    bearer = await _token(client, app)
    done = await bearer.post(f"{ORG}/plugins/install", json=HELLO_INSTALL)
    assert done.status_code == 201, done.text
    assert (await client.get(f"{ORG}/plugin-approvals")).json()["items"] == []
    actions = await _actions()
    names = [a for a, _ in actions]
    assert names.index("plugin.approval.waived") < names.index("plugin.install")
    waived = dict(actions)["plugin.approval.waived"]
    assert waived["approval"] == "deployment" and waived["reasons"]
    assert "TRANIBOR_PLUGIN_SECOND_APPROVAL=false" in waived["waived_by"]
    assert dict(actions)["plugin.install"]["approval"] == "deployment"


async def test_off_a_person_install_is_audited_as_the_deployments_waiver(
    client: AsyncClient, admin: str, kube: FakeKubernetesApi, switch: Any
) -> None:
    switch(False)
    done = await client.post(f"{ORG}/plugins/install", json=HELLO_INSTALL)
    assert done.status_code == 201, done.text
    assert dict(await _actions())["plugin.install"]["approval"] == "deployment"
