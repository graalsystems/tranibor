# SPDX-License-Identifier: Apache-2.0
"""The option to sign the merge off by the approver (ADR TRANIBOR-3): saved, or refused with its reason."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient


@pytest.fixture(autouse=True)
def _not_the_platform_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # The platform's own `TRANIBOR_ENV=prod` would refuse the test settings (dev sign-in in prod).
    monkeypatch.delenv("TRANIBOR_ENV", raising=False)


async def _save(client: AsyncClient, project: dict[str, Any], type_: str, config: dict[str, Any]) -> Any:
    url = f"/api/v1/projects/{project['id']}/connectors/scm"
    return await client.put(url, json={"type": type_, "config": config})


async def test_the_option_is_saved_when_the_merge_can_carry_it(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    saved = await _save(client, project, "github", {"sign_off_merge": True, "merge_queue": False})
    assert saved.status_code in {200, 201}, saved.text
    assert saved.json()["config"]["sign_off_merge"] is True
    again = await _save(client, project, "github", {"merge_queue": False})
    assert again.status_code in {200, 201} and not again.json()["config"].get("sign_off_merge")


@pytest.mark.parametrize(
    "type_,config,reason",
    [
        ("github", {"sign_off_merge": True}, "merge_queue"),
        ("github", {"sign_off_merge": True, "merge_queue": False, "merge_method": "REBASE"}, "rebase"),
        ("gitlab", {"sign_off_merge": True, "project": "g/p"}, "only the GitHub connector"),
    ],
)
async def test_an_option_the_merge_cannot_carry_is_refused_with_its_reason(
    client: AsyncClient, project: dict[str, Any], type_: str, config: dict[str, Any], reason: str
) -> None:
    refused = await _save(client, project, type_, config)
    assert refused.status_code == 422, refused.text
    assert reason in refused.text
