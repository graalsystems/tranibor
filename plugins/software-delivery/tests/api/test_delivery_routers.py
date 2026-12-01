# SPDX-License-Identifier: Apache-2.0
"""The delivery half of `apps/api/tests/test_bare_routers.py`: a run's diff, the Tekton
webhook, the software project's default workflow. These routes are the `software-delivery` plugin's
since round D of ADR 0181 (S83-05c): without its extension the API serves none of them, so their tests run
here, with the plugin, on the API suite's fixtures."""

from __future__ import annotations

import json
from typing import Any

import pytest
from httpx import AsyncClient


async def _internal(client: AsyncClient, project: dict[str, Any]) -> dict[str, Any]:
    """The test project receives its requests IN Tranibor, and a first one is placed."""
    put = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    assert put.status_code in {200, 201}, put.text
    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items",
        json={"title": "A project manager", "body": "6 months", "size": "M"},
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _run(project: dict[str, Any], item: dict[str, Any], **fields: Any) -> str:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        run = Run(
            work_item_id=item["id"],
            project_id=project["id"],
            stage_role="implement",
            attempt=1,
            status=fields.pop("status", "succeeded"),
            backend="claude-code",
            model="platform/standard",
            **fields,
        )
        session.add(run)
        await session.flush()
        return str(run.id)


async def test_a_run_s_diff_says_which_files_are_in_scope(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _internal(client, project)
    run_id = await _run(
        project,
        item,
        allowed_paths=["src/**"],
        result={
            "schema": "choregos/StageResult/v1",
            "status": "done",
            "summary": "ok",
            "artifacts": {
                "reports": {
                    "diff_files": json.dumps(
                        [
                            {"path": "src/a.py", "additions": 3, "deletions": 1},
                            {"path": "infra/main.tf", "status": "added"},
                        ]
                    )
                }
            },
        },
    )
    diff = (await client.get(f"/api/v1/runs/{run_id}/diff")).json()
    assert {f["path"]: f["in_scope"] for f in diff["files"]} == {"src/a.py": True, "infra/main.tf": False}


async def test_a_run_without_a_diff_report_has_no_files(client: AsyncClient, project: dict[str, Any]) -> None:
    item = await _internal(client, project)
    run_id = await _run(project, item)
    assert (await client.get(f"/api/v1/runs/{run_id}/diff")).json()["files"] == []


async def test_a_tekton_cloudevent_is_routed_only_once(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import get_settings

    # This test assumes an empty webhook secret (test environment): it says so, instead of
    # depending on what another part of the session may have set (#259).
    monkeypatch.setattr(get_settings(), "generic_webhook_secret", "")
    body = {
        "pipelineRun": {
            "metadata": {
                "name": "run-1",
                "labels": {
                    "tranibor/project": "billing-api",
                    "tranibor/work-item": "BILLING-API-1",
                    "tranibor/sha": "abc",
                },
            }
        }
    }
    headers = {"ce-type": "dev.tekton.event.pipelinerun.successful.v1", "ce-id": "ev-1"}
    first = await client.post("/api/v1/webhooks/tekton", json=body, headers=headers)
    assert first.status_code == 202 and first.json()["duplicate"] is False
    second = await client.post("/api/v1/webhooks/tekton", json=body, headers=headers)
    assert second.json()["duplicate"] is True, "same ce-id: nothing is routed twice"


async def test_a_project_with_a_repository_still_receives_default_simple(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    assert project["workflow_name"] == "default-simple", "D14 is unchanged for a software project"


async def test_tekton_webhook_accepts_token_and_no_longer_the_former_parameter(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """It had no check at all. Tekton's CloudEvents sink adds no header: the secret also travels in the
    URL (`?token=`). The former parameter, removed in 0.24.0 (S45-49), authenticates nothing."""
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_GENERIC_WEBHOOK_SECRET", "s3cret-tekton")
    reset_settings_cache()
    body = {"pipelineRun": {"metadata": {"name": "r", "labels": {"tranibor/project": "billing-api"}}}}
    headers = {"ce-type": "dev.tekton.event.pipelinerun.successful.v1"}
    try:
        no_secret = await client.post(
            "/api/v1/webhooks/tekton", json=body, headers={**headers, "ce-id": "t-1"}
        )
        forged = await client.post(
            "/api/v1/webhooks/tekton",
            json=body,
            headers={**headers, "ce-id": "t-2", "x-tranibor-secret": "non"},
        )
        assert no_secret.status_code == 401 and forged.status_code == 401
        header = await client.post(
            "/api/v1/webhooks/tekton",
            json=body,
            headers={**headers, "ce-id": "t-3", "x-tranibor-secret": "s3cret-tekton"},
        )
        former_parameter = await client.post(
            "/api/v1/webhooks/tekton",
            params={"jeton": "s3cret-tekton"},  # lang: fr-ok - removed, asserted gone
            json=body,
            headers={**headers, "ce-id": "t-4"},
        )
        with_token = await client.post(
            "/api/v1/webhooks/tekton",
            params={"token": "s3cret-tekton"},
            json=body,
            headers={**headers, "ce-id": "t-5"},
        )
        wrong_token = await client.post(
            "/api/v1/webhooks/tekton",
            params={"token": "non"},
            json=body,
            headers={**headers, "ce-id": "t-6"},
        )
        assert header.status_code == 202 and with_token.status_code == 202
        assert former_parameter.status_code == 401, "the former parameter carries no secret any more"
        assert wrong_token.status_code == 401
    finally:
        reset_settings_cache()


async def test_without_a_secret_the_tekton_webhook_is_refused_outside_development(
    client: AsyncClient, org: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import config

    settings = config.get_settings()
    monkeypatch.setattr(settings, "env", "prod")
    monkeypatch.setattr(settings, "generic_webhook_secret", "")
    refusal = await client.post(
        "/api/v1/webhooks/tekton",
        json={},
        headers={"ce-type": "dev.tekton.event.pipelinerun.started.v1", "ce-id": "p-1"},
    )
    assert refusal.status_code == 401 and "TRANIBOR_GENERIC_WEBHOOK_SECRET" in refusal.text
