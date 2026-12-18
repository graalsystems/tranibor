# SPDX-License-Identifier: Apache-2.0
"""A workflow that takes a release train is no longer published, and a version published before is still read
(ADR 0302, S58-30b)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

ORG = "/api/v1/orgs/northwind"
SHIPPING = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: shipping, version: 1 }
initial: open
actors:
  dev: { type: human, group: dev }
states:
  open: { display: Open }
  merged: { display: Merged }
  prod: { display: In production, terminal: true, production: true }
transitions:
  - { id: t-merge, from: open, to: merged, by: dev }
  - { id: t-ship, from: merged, to: prod, via: release_train, train: { env: prod } }
"""


async def _project(client: AsyncClient, slug: str, template: str | None) -> dict[str, Any]:
    config: dict[str, Any] = {"slug": slug, "org": "northwind"}
    if template is None or template.startswith("github-"):
        config["delivery"] = {
            "repo": {"url": "https://github.com/northwind/sandbox.git", "default_branch": "main"}
        }
    created = await client.post(
        f"{ORG}/projects", json={"slug": slug, "name": slug, "template_ref": template, "config": config}
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def test_a_train_is_no_longer_published_and_a_version_published_before_still_reads(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S58-30b: the publication, the restoration and the editor's check refuse it, naming what to write; the
    version published before stays active, read and shown with its train."""
    from tranibor_core.dsl import validator

    created = await _project(client, "hr-3", "joiners-leavers")
    route = f"/api/v1/projects/{created['id']}/workflows"
    with monkeypatch.context() as before:
        before.setattr(validator, "RETIRED_CARRIERS", frozenset())
        assert (await client.put(f"{route}/shipping", json={"yaml": SHIPPING})).is_success

    checked = (await client.post(f"{route}/validate", json={"yaml": SHIPPING})).json()
    assert checked["valid"] is False and checked["document"]["metadata"]["name"] == "shipping"
    assert [e["code"] for e in checked["errors"]] == ["workflow.release_train_retired"]
    for refused in (
        await client.put(f"{route}/shipping", json={"yaml": SHIPPING}),
        await client.post(f"{route}/shipping/versions/1/restore"),
    ):
        assert refused.status_code == 422
        assert "gitops.sync" in refused.text and "applications_healthy" in refused.text

    read = (await client.get(f"{route}/shipping")).json()
    assert (read["version"], read["is_active"]) == (1, True)
    assert read["json"]["transitions"][1]["via"] == "release_train"
