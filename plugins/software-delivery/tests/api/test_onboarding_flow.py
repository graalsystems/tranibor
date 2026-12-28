# SPDX-License-Identifier: Apache-2.0
"""A merge reaches its work item and boards no release train (ADR 0302, S58-30c), even where the work item's
stored workflow still names one: the webhook used to board it, with the approval that workflow required (ADR
0041)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_testkit.delivery.train_templates import train_template

STUDY = """apiVersion: tranibor/v1
kind: Workflow
metadata: { name: study, version: 1 }
actors:
  architect: { type: agent, role: architect, model: "profile:standard" }
  platform: { type: system }
states:
  inbox: { display: Inbox, kind: wait }
  written: { display: ADR written }
  pr_open: { display: PR open }
  merged: { display: Merged, terminal: true }
transitions:
  - { id: t-write, from: inbox, to: written, by: architect, outputs: [adr_markdown] }
  - { id: t-pr, from: written, to: pr_open, by: platform, does: open_pr }
  - { id: t-merge, from: pr_open, to: merged, by: platform, does: merge_pr, gates: [ci_green] }
"""


async def _post(client: AsyncClient, event: str, delivery: str, body: dict[str, Any]) -> None:
    response = await client.post(
        "/api/v1/webhooks/github",
        content=json.dumps(body).encode(),
        headers={
            "X-GitHub-Event": event,
            "X-GitHub-Delivery": delivery,
            "content-type": "application/json",
        },
    )
    assert response.status_code == 202, response.text


async def _merged_work_item(client: AsyncClient, number: int, labels: list[str]) -> None:
    repo = {"full_name": "northwind/billing-api"}
    issue = {"number": number, "title": f"work item {number}", "labels": [{"name": n} for n in labels]}
    who = {"login": "a"}
    labeling = {"action": "labeled", "repository": repo, "issue": issue, "label": {"name": "agent-ready"}}
    await _post(client, "issues", f"labeled-{number}", {**labeling, "sender": who})
    pr = {
        "number": 100 + number,
        "merged": True,
        "html_url": f"https://github.com/northwind/billing-api/pull/{number}",
        "head": {"ref": f"tranibor/{number}-x", "sha": f"sha{number}"},
        "base": {"ref": "main"},
        "labels": [],
    }
    merge = {"action": "closed", "repository": repo, "pull_request": pr, "sender": who}
    await _post(client, "pull_request", f"merge-{number}", merge)


def _signalled() -> set[str]:
    """The workflows the merges signalled or started with a signal."""
    from tranibor_api.temporal import get_temporal

    return {
        workflow_id
        for workflow_id, _name, payload in get_temporal().signals  # type: ignore[attr-defined]
        if payload.get("type") == "scm.pr.merged" or "work_item_key" in payload
    }


@pytest.mark.usefixtures("train_templates")
async def test_a_merged_work_item_boards_no_train_whatever_its_workflow_says(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    pid = project["id"]
    careful_yaml = train_template("advanced").replace("name: advanced", "name: careful", 1)
    for name, text in (("study", STUDY), ("careful", careful_yaml)):
        published = await client.put(f"/api/v1/projects/{pid}/workflows/{name}", json={"yaml": text})
        assert published.status_code in {200, 201}, published.text
    routing = {
        "default": "default-simple",
        "rules": [
            {"when": {"labels_any": ["adr"]}, "workflow": "study"},
            {"when": {"labels_any": ["careful"]}, "workflow": "careful"},
        ],
    }
    assert (await client.put(f"/api/v1/projects/{pid}/workflow-routing", json=routing)).status_code == 200

    await _merged_work_item(client, 1, ["agent-ready"])
    await _merged_work_item(client, 2, ["agent-ready", "adr"])
    await _merged_work_item(client, 3, ["agent-ready", "careful"])

    interpreters = {f"wi-northwind/billing-api/northwind_billing-api-{number}" for number in (1, 2, 3)}
    assert _signalled() == interpreters, "each work item's interpreter, and no train"
